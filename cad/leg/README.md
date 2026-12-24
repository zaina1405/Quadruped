# Leg meshes

Exported from the Fusion design "Robot dog Assembly" v13. One leg: Upper Leg:4, Bottom Forearm:3, Servo Horn:1.

## STL files

Binary STL, mm, assembly coordinates (z up), drawn pose: thigh -45, knee -90, abduction 0, horn +50 relative to the thigh.

| File | Contents | Moves with |
|---|---|---|
| `base.stl` | Abduction servo mount, its screws, and the baseplate cropped to x 255 to 375, y -65 to 10 | Fixed |
| `servo_abd.stl` | Abduction servo | Fixed |
| `servo_hip.stl` | Hip pitch servo | Abduction |
| `abd.stl` | Shoulder mount and screws | Abduction |
| `servo_knee.stl` | Knee servo | Thigh |
| `thigh.stl` | Upper leg, knee pin, screws | Thigh |
| `horn.stl` | Knee horn | Horn |
| `shank.stl` | Forearm and crank, without the foot | Shank |
| `foot.stl` | Foot ball | Shank |

The forearm is one body in the CAD. It is split here at a 17.6 mm sphere around the foot centre. The CAD draws it 0.35 mm off the knee pin, so `shank.stl` and `foot.stl` are moved by (+0.25, 0, +0.25) to centre them on the pin. The pushrod, ball joints and test stand are not in the CAD.

## Axes (mm, assembly coordinates)

| Joint | Point | Direction for a positive angle (right-hand rule) |
|---|---|---|
| Abduction | (281.20, -9.85, 16.70) | (+1, 0, 0), foot swings outward |
| Hip pitch | (281.20, 36.54, 17.05) | (0, -1, 0) |
| Knee | (342.72, 36.54, -44.47) | (0, -1, 0) |
| Knee servo and horn | (302.20, 36.54, -3.46) | (0, -1, 0) |

The leg plane is y = 36.54 and outward is +y. Foot ball centre: (275.64, 36.54, -111.44).

## GLB

`robot-dog-leg.glb` holds the same leg as one jointed model in metres, y up. (CAD x, y, z becomes x, z, -y.) The root is on the abduction axis at x = 281.20.

- Node tree: `leg` > `baseplate`, `fixed`, `abduction` > `thigh` > `horn`, `shank`.
- Set `abduction.rotation.x`, and `rotation.z` of `thigh`, `shank` (knee angle) and `horn`, in radians. Each angle is the joint angle itself, with no offset.
- `horn_hole`, `crank_hole` and `foot_centre` are empty marker nodes.
- `baseplate` is the whole plate; hide it if it is not wanted.
