# Canonical MenuMotion Blender RenderSpecs

This reference provides valid, pre-tested `RenderSpec` parameter configurations for MenuMotion's `BlenderAdapter` (`hero_object_closeup@1`).

---

## Spec 1: Catalytic Tubular Microbot with Oxygen Bubbles (Propulsion)

Demonstrates forward recoil thrust via continuous microbubble ejection from tubular interior:

```json
{
  "adapter": "blender",
  "template": "hero_object_closeup@1",
  "params": {
    "object": "tube_motor",
    "view": "exterior",
    "camera": "dolly_in",
    "action": "propulsion",
    "bubbles": 0.85,
    "cargo_count": 0,
    "render_style": "realistic"
  },
  "timing": {
    "fps": 30,
    "frames": 180
  },
  "resolution": [1920, 1080],
  "quality": "final",
  "alpha": false
}
```

---

## Spec 2: Cutaway Layer Architecture (Mechanism Step)

Reveals internal concentric Pt/Fe/Ti catalyst and magnetic band layers under slow orbital rotation:

```json
{
  "adapter": "blender",
  "template": "hero_object_closeup@1",
  "params": {
    "object": "tube_motor",
    "view": "cutaway",
    "camera": "orbit",
    "action": "propulsion",
    "bubbles": 0.3,
    "cargo_count": 0,
    "render_style": "realistic"
  },
  "timing": {
    "fps": 30,
    "frames": 240
  },
  "resolution": [1920, 1080],
  "quality": "final",
  "alpha": false
}
```

---

## Spec 3: External Magnetic Steering with Vector Field Lines

Illustrates rotating external magnetic field steering the microbot in real-time with illuminated guide curves:

```json
{
  "adapter": "blender",
  "template": "hero_object_closeup@1",
  "params": {
    "object": "tube_motor",
    "view": "exterior",
    "camera": "orbit",
    "action": "field_steering",
    "bubbles": 0.5,
    "cargo_count": 0,
    "render_style": "realistic"
  },
  "timing": {
    "fps": 30,
    "frames": 210
  },
  "resolution": [1920, 1080],
  "quality": "final",
  "alpha": false
}
```

---

## Spec 4: Janus Catalytic Micro-Sphere with Attached Gold Cargo

Displays asymmetric hemispherical catalytic sphere carrying 8 spherical drug/cargo nanoparticles:

```json
{
  "adapter": "blender",
  "template": "hero_object_closeup@1",
  "params": {
    "object": "janus_sphere",
    "view": "exterior",
    "camera": "orbit",
    "action": "cargo_transport",
    "bubbles": 0.4,
    "cargo_count": 8,
    "render_style": "realistic"
  },
  "timing": {
    "fps": 30,
    "frames": 180
  },
  "resolution": [1920, 1080],
  "quality": "final",
  "alpha": false
}
```

---

## Spec 5: Fast Workbench Preview (Draft Inspection)

For instant author storyboard review (~1s/frame on CPU) using Workbench flat studio materials:

```json
{
  "adapter": "blender",
  "template": "hero_object_closeup@1",
  "params": {
    "object": "tube_motor",
    "view": "cutaway",
    "camera": "dolly_in",
    "action": "propulsion",
    "bubbles": 0.5,
    "cargo_count": 4,
    "render_style": "shaded"
  },
  "timing": {
    "fps": 15,
    "frames": 45
  },
  "resolution": [640, 360],
  "quality": "preview",
  "alpha": false
}
```
