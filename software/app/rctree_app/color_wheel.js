import iro from "iro";

// Circular colour picker (iro.js): hue/saturation wheel, intensity slider
// and a white temperature slider.
export default {
  template: "<div></div>",
  props: { value: String, size: Number, kelvin: Boolean },
  mounted() {
    const layout = [
      { component: iro.ui.Wheel, options: { wheelLightness: false } },
      { component: iro.ui.Slider, options: { sliderType: "value" } },
    ];
    if (this.kelvin) {
      layout.push({ component: iro.ui.Slider,
                    options: { sliderType: "kelvin", minTemperature: 2000, maxTemperature: 10000 } });
    }
    this.picker = new iro.ColorPicker(this.$el, {
      width: this.size || 240,
      color: this.value || "#ffffff",
      borderWidth: 2,
      borderColor: "#1e293b",
      layoutDirection: "vertical",
      handleRadius: 9,
      layout,
    });
    const send = (name) => (c) => this.$emit(name, { hex: c.hexString, value: c.value });
    this.picker.on("input:change", send("change"));
    this.picker.on("input:end", send("end"));
  },
  methods: {
    setColor(hex) {
      if (this.picker && hex) this.picker.color.hexString = hex;
    },
  },
};
