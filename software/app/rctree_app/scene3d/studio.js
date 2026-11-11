import { THREE } from "nicegui-scene";

// Studio light rig: sky/ground hemisphere light, warm key, cool fill and a
// rim light, a soft backdrop and a floor disc. set_level(k), k = 0..1,
// scales everything (incl. the scene's built-in lights and the background)
// so the studio follows the room light measured by the tree's sensor.
const DARK_BG = new THREE.Color("#05070b");
const LIGHT_BG = new THREE.Color("#d5dae1");
const DARK_FLOOR = new THREE.Color("#0b0f15");
const LIGHT_FLOOR = new THREE.Color("#8a9099");

export default class Studio {
  create_mesh(level) {
    const g = new THREE.Group();
    this.group = g;

    this.hemi = new THREE.HemisphereLight(0xffffff, 0x9aa1ab, 1.0);
    this.hemi.position.set(0, 0, 1);
    this.key = new THREE.DirectionalLight(0xfff1df, 1.0);
    this.key.position.set(-130, -170, 210);
    this.fill = new THREE.DirectionalLight(0xdce6ff, 1.0);
    this.fill.position.set(170, -80, 90);
    this.rim = new THREE.DirectionalLight(0xffffff, 1.0);
    this.rim.position.set(60, 190, 170);
    this.lights = [
      [this.hemi, 0.25, 1.9],
      [this.key, 0.15, 2.6],
      [this.fill, 0.05, 1.0],
      [this.rim, 0.25, 1.8],
    ];

    this.floor = new THREE.Mesh(
      new THREE.CircleGeometry(900, 128),
      new THREE.MeshStandardMaterial({ color: LIGHT_FLOOR, roughness: 0.95, metalness: 0.0 }),
    );
    this.floor.position.set(0, 0, -0.6);
    g.add(this.hemi, this.key, this.fill, this.rim, this.floor);
    this.level = level;
    return g;
  }

  created() {
    this.set_level(this.level);
  }

  set_level(k) {
    k = Math.max(0, Math.min(1, k));
    this.level = k;
    for (const [light, lo, hi] of this.lights) light.intensity = lo + (hi - lo) * k;
    this.floor.material.color.lerpColors(DARK_FLOOR, LIGHT_FLOOR, k);

    // the root THREE.Scene: background + NiceGUI's built-in ambient/directional
    let root = this.group;
    while (root.parent) root = root.parent;
    if (!root.isScene) {
      setTimeout(() => this.set_level(k), 100); // not attached yet
      return;
    }
    const bg = new THREE.Color().lerpColors(DARK_BG, LIGHT_BG, k);
    root.background = bg;
    // seamless cyclorama: the floor fades into the backdrop with distance
    root.fog = new THREE.Fog(bg, 170, 520);
    for (const child of root.children) {
      if (child.isAmbientLight || (child.isDirectionalLight && !this.group.children.includes(child))) {
        if (child.userData.base === undefined) child.userData.base = child.intensity;
        child.intensity = child.userData.base * (0.08 + 0.22 * k);
      }
    }
  }
}
