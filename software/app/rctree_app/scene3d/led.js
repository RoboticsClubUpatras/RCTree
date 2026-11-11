import { THREE } from "nicegui-scene";

// An LED: an unlit core that always shows the true colour, plus an additive
// glow sprite whose strength follows the LED's brightness.
let glowTexture = null;

function makeGlowTexture() {
  const size = 128;
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const ctx = c.getContext("2d");
  const grad = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
  grad.addColorStop(0.0, "rgba(255,255,255,1)");
  grad.addColorStop(0.18, "rgba(255,255,255,0.75)");
  grad.addColorStop(0.45, "rgba(255,255,255,0.18)");
  grad.addColorStop(1.0, "rgba(255,255,255,0)");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, size, size);
  return new THREE.CanvasTexture(c);
}

export default class Led {
  create_mesh(radius, glowSize) {
    if (!glowTexture) glowTexture = makeGlowTexture();
    const g = new THREE.Group();
    this.core = new THREE.Mesh(
      new THREE.SphereGeometry(radius, 20, 14),
      new THREE.MeshBasicMaterial({ color: 0x9a9a9a }),
    );
    this.glow = new THREE.Sprite(
      new THREE.SpriteMaterial({
        map: glowTexture,
        color: 0x000000,
        transparent: true,
        opacity: 0,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      }),
    );
    this.glow.scale.set(glowSize, glowSize, 1);
    g.add(this.core, this.glow);
    return g;
  }

  set_glow_size(size) {
    this.glow.scale.set(size, size, 1);
  }

  // called by the scene for .material(color, opacity): opacity = glow strength
  apply_material({ color, opacity }) {
    this.core.material.color.set(color);
    this.glow.material.color.set(color);
    this.glow.material.opacity = opacity;
  }
}
