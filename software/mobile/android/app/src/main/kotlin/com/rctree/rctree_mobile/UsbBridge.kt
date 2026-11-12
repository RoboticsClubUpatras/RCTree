package com.rctree.rctree_mobile

import android.app.Activity
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbEndpoint
import android.hardware.usb.UsbInterface
import android.hardware.usb.UsbManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.EventChannel
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import java.util.concurrent.Executors

/**
 * USB host bridge for the tree (lib/core/usb_bridge.dart).
 *
 * Android does not let apps use a USB network adapter it did not configure
 * itself, so the app claims the tree's CDC-NCM interfaces (detaching a kernel
 * driver if one bound) and the Dart side speaks NCM directly. The same bridge
 * drives the STM32 ROM bootloader for firmware updates.
 */
class UsbBridge(private val activity: Activity, messenger: BinaryMessenger) :
    MethodChannel.MethodCallHandler {

    companion object {
        const val ACTION_PERMISSION = "com.rctree.rctree_mobile.USB_PERMISSION"
    }

    private val usb = activity.getSystemService(Context.USB_SERVICE) as UsbManager
    private val main = Handler(Looper.getMainLooper())
    private val io = Executors.newSingleThreadExecutor()
    private var conn: UsbDeviceConnection? = null
    private var device: UsbDevice? = null
    private val claimed = mutableListOf<UsbInterface>()
    private var epOut: UsbEndpoint? = null
    private var epIn: UsbEndpoint? = null
    @Volatile private var reading = false
    private var reader: Thread? = null
    private var inSink: EventChannel.EventSink? = null
    private var evSink: EventChannel.EventSink? = null
    private val pending = mutableMapOf<String, MutableList<MethodChannel.Result>>()

    private val receiver = object : BroadcastReceiver() {
        override fun onReceive(ctx: Context, intent: Intent) {
            val dev = intentDevice(intent)
            when (intent.action) {
                ACTION_PERMISSION -> {
                    val ok = intent.getBooleanExtra(UsbManager.EXTRA_PERMISSION_GRANTED, false)
                    val name = dev?.deviceName ?: return
                    pending.remove(name)?.forEach { it.success(ok) }
                    emit("permission", name, ok)
                }
                UsbManager.ACTION_USB_DEVICE_DETACHED -> {
                    if (dev != null && dev.deviceName == device?.deviceName) closeInternal()
                    emit("detached", dev?.deviceName)
                }
                UsbManager.ACTION_USB_DEVICE_ATTACHED -> emit("attached", dev?.deviceName)
            }
        }
    }

    init {
        MethodChannel(messenger, "rctree/usb").setMethodCallHandler(this)
        EventChannel(messenger, "rctree/usb_in").setStreamHandler(object : EventChannel.StreamHandler {
            override fun onListen(a: Any?, sink: EventChannel.EventSink) { inSink = sink }
            override fun onCancel(a: Any?) { inSink = null }
        })
        EventChannel(messenger, "rctree/usb_events").setStreamHandler(object : EventChannel.StreamHandler {
            override fun onListen(a: Any?, sink: EventChannel.EventSink) { evSink = sink }
            override fun onCancel(a: Any?) { evSink = null }
        })
        val own = IntentFilter(ACTION_PERMISSION)
        val sys = IntentFilter().apply {
            addAction(UsbManager.ACTION_USB_DEVICE_DETACHED)
            addAction(UsbManager.ACTION_USB_DEVICE_ATTACHED)
        }
        if (Build.VERSION.SDK_INT >= 33) {
            activity.registerReceiver(receiver, own, Context.RECEIVER_NOT_EXPORTED)
            activity.registerReceiver(receiver, sys, Context.RECEIVER_EXPORTED)
        } else {
            activity.registerReceiver(receiver, own)
            activity.registerReceiver(receiver, sys)
        }
    }

    fun dispose() {
        closeInternal()
        try { activity.unregisterReceiver(receiver) } catch (_: Exception) {}
        io.shutdown()
    }

    /** The activity was (re)started by plugging a tree in (intent filter). */
    fun onIntent(intent: Intent?) {
        if (intent?.action == UsbManager.ACTION_USB_DEVICE_ATTACHED) {
            emit("attached", intentDevice(intent)?.deviceName)
        }
    }

    private fun intentDevice(intent: Intent): UsbDevice? =
        if (Build.VERSION.SDK_INT >= 33)
            intent.getParcelableExtra(UsbManager.EXTRA_DEVICE, UsbDevice::class.java)
        else @Suppress("DEPRECATION") intent.getParcelableExtra(UsbManager.EXTRA_DEVICE)

    private fun emit(event: String, name: String?, ok: Boolean? = null) {
        main.post {
            evSink?.success(mapOf("event" to event, "name" to name, "ok" to ok))
        }
    }

    private fun find(name: String?): UsbDevice? = usb.deviceList[name]

    override fun onMethodCall(call: MethodCall, result: MethodChannel.Result) {
        try {
            when (call.method) {
                "list" -> result.success(usb.deviceList.values.map { d ->
                    val perm = usb.hasPermission(d)
                    mapOf(
                        "name" to d.deviceName, "vid" to d.vendorId, "pid" to d.productId,
                        "product" to (try { d.productName } catch (_: Exception) { null }),
                        "serial" to (if (perm) try { d.serialNumber } catch (_: Exception) { null } else null),
                        "permission" to perm,
                    )
                })
                "permission" -> permission(call.argument<String>("name"), result)
                "openNcm" -> result.success(openNcm(call.argument<String>("name")!!))
                "openDfu" -> result.success(openDfu(call.argument<String>("name")!!))
                "write" -> {
                    val data = call.argument<ByteArray>("data")!!
                    val c = conn; val ep = epOut
                    if (c == null || ep == null) return result.error("closed", "not connected", null)
                    io.execute {
                        val n = c.bulkTransfer(ep, data, data.size, 1000)
                        main.post {
                            if (n >= 0) result.success(n) else result.error("io", "bulk write failed", null)
                        }
                    }
                }
                "control" -> {
                    val c = conn ?: return result.error("closed", "not connected", null)
                    val len = call.argument<Int>("length")!!
                    io.execute {
                        val buf = ByteArray(len)
                        val n = c.controlTransfer(call.argument<Int>("type")!!, call.argument<Int>("req")!!,
                            call.argument<Int>("value")!!, call.argument<Int>("index")!!, buf, len,
                            call.argument<Int>("timeout") ?: 2000)
                        main.post { result.success(if (n >= 0) buf.copyOf(n) else null) }
                    }
                }
                "controlOut" -> {
                    val c = conn ?: return result.error("closed", "not connected", null)
                    val data = call.argument<ByteArray>("data")
                    io.execute {
                        val n = c.controlTransfer(call.argument<Int>("type")!!, call.argument<Int>("req")!!,
                            call.argument<Int>("value")!!, call.argument<Int>("index")!!, data,
                            data?.size ?: 0, call.argument<Int>("timeout") ?: 5000)
                        main.post { result.success(n) }
                    }
                }
                "close" -> { closeInternal(); result.success(null) }
                else -> result.notImplemented()
            }
        } catch (e: Exception) {
            result.error("usb", e.message ?: e.toString(), null)
        }
    }

    private fun permission(name: String?, result: MethodChannel.Result) {
        val d = find(name) ?: return result.success(false)
        if (usb.hasPermission(d)) return result.success(true)
        val first = pending[d.deviceName] == null
        pending.getOrPut(d.deviceName) { mutableListOf() }.add(result)
        if (!first) return
        var flags = PendingIntent.FLAG_UPDATE_CURRENT
        if (Build.VERSION.SDK_INT >= 31) flags = flags or PendingIntent.FLAG_MUTABLE
        val pi = PendingIntent.getBroadcast(activity, 0,
            Intent(ACTION_PERMISSION).setPackage(activity.packageName), flags)
        usb.requestPermission(d, pi)
    }

    private fun open(name: String): UsbDeviceConnection {
        closeInternal()
        val d = find(name) ?: throw IllegalStateException("device is gone")
        if (!usb.hasPermission(d)) throw IllegalStateException("no USB permission")
        val c = usb.openDevice(d) ?: throw IllegalStateException("cannot open the device")
        conn = c
        device = d
        return c
    }

    private fun claim(c: UsbDeviceConnection, i: UsbInterface) {
        if (!c.claimInterface(i, true)) throw IllegalStateException("cannot claim interface ${i.id}")
        claimed.add(i)
    }

    private fun openNcm(name: String): ByteArray {
        val c = open(name)
        val d = device!!
        val ifaces = (0 until d.interfaceCount).map { d.getInterface(it) }
        val comm = ifaces.firstOrNull {
            it.interfaceClass == UsbConstants.USB_CLASS_COMM && it.interfaceSubclass == 0x0D
        } ?: throw IllegalStateException("not a CDC-NCM device")
        val data0 = ifaces.firstOrNull { it.id == comm.id + 1 && it.alternateSetting == 0 }
        val data1 = ifaces.firstOrNull {
            it.id == comm.id + 1 && it.interfaceClass == UsbConstants.USB_CLASS_CDC_DATA &&
                it.endpointCount >= 2
        } ?: throw IllegalStateException("no NCM data interface")
        claim(c, comm)
        claim(c, data0 ?: data1)
        // alternate 1 turns the link on (the tree then answers on its data endpoints)
        if (!c.setInterface(data1)) throw IllegalStateException("cannot select the NCM data setting")
        for (k in 0 until data1.endpointCount) {
            val ep = data1.getEndpoint(k)
            if (ep.type != UsbConstants.USB_ENDPOINT_XFER_BULK) continue
            if (ep.direction == UsbConstants.USB_DIR_IN) epIn = ep else epOut = ep
        }
        if (epIn == null || epOut == null) throw IllegalStateException("NCM bulk endpoints missing")
        startReader(c, epIn!!)
        return c.rawDescriptors
    }

    private fun openDfu(name: String): ByteArray {
        val c = open(name)
        val d = device!!
        val dfu = (0 until d.interfaceCount).map { d.getInterface(it) }
            .firstOrNull { it.id == 0 && it.alternateSetting == 0 } ?: d.getInterface(0)
        claim(c, dfu)
        c.setInterface(dfu)
        return c.rawDescriptors
    }

    private fun startReader(c: UsbDeviceConnection, ep: UsbEndpoint) {
        reading = true
        reader = Thread({
            val buf = ByteArray(16384)
            while (reading) {
                val n = c.bulkTransfer(ep, buf, buf.size, 250)
                if (n > 0) {
                    val chunk = buf.copyOf(n)
                    main.post { inSink?.success(chunk) }
                }
            }
        }, "rctree-usb-in").apply { isDaemon = true; start() }
    }

    private fun closeInternal() {
        reading = false
        reader?.join(600)
        reader = null
        val c = conn
        if (c != null) {
            for (i in claimed) try { c.releaseInterface(i) } catch (_: Exception) {}
            try { c.close() } catch (_: Exception) {}
        }
        claimed.clear()
        conn = null
        device = null
        epIn = null
        epOut = null
    }
}
