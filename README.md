# NORA: Natural Language Orchestrated Robotics Agent

[![Live Demo](https://img.shields.io/badge/Live%20Demo-armnora.netlify.app-00f0ff?style=flat-square&logo=netlify)]([https://armnora.netlify.app](https://www.linkedin.com/feed/update/urn:li:activity:7528170620056928256))
[![ROS 2 Humble](https://img.shields.io/badge/ROS%202-Humble-blue?style=flat-square&logo=ros)](https://docs.ros.org/en/humble/)
[![Foxglove Studio](https://img.shields.io/badge/Telemetry-Foxglove%20Studio-purple?style=flat-square)](https://foxglove.dev/)

NORA turns plain English into physically checked robot actions for a tabletop 6-DOF arm (UR5e-style link lengths and joints). You say what you need, not what to do. NORA works out which object helps, checks the robot can really do it, and only then moves.

**Live demo:** https://armnora.netlify.app

```text
User: "I am bored"
NORA: Understands the need         -> hand the user something to play with
      Scores the options (SayCan)  -> tennis ball: usefulness 0.92, feasibility 0.97, score 94%
      Looks with the wrist camera  -> finds the ball on the table
      Plans and moves              -> pick -> carry to the handover mat -> set down -> home
```

## How it decides: SayCan and the affordance score

NORA follows the idea of **SayCan** ([Ahn et al., "Do As I Can, Not As I Say", 2022](https://arxiv.org/abs/2204.01691)): a language model says what would be *useful*, and an affordance check says what is *possible*. A skill runs only if both agree.

```text
score = usefulness^0.6 x feasibility^0.4        (block the action below 0.30)
```

- **Usefulness:** how well the object and skill match the request.
- **Feasibility:** can the arm reach it (inverse kinematics, checked back with forward kinematics), is the approach free of collisions, and is the object actually on the table?
- **Guardrails:** an object the camera has not seen blocks motion; unreachable targets, impossible requests ("fly", "dance") and unsafe language are rejected.

Details: [docs/affordance_scoring.md](docs/affordance_scoring.md). The language model is a small trained classifier (TF-IDF + Naive Bayes, [ml/](ml/README.md)) that runs in Python for ROS and as a TypeScript port in the browser.

## Tech stack

| Layer | Technology |
|---|---|
| Web simulator | React, TypeScript, Vite, Three.js |
| Physics | Rapier (WebAssembly), 240 Hz: real friction, mass and contact sensing |
| Vision | Simulated wrist RGB-D camera, OpenCV.js, YOLOX-Tiny (ONNX Runtime) |
| Language | TF-IDF + Naive Bayes intent model, commonsense and slot rules |
| Robotics | ROS 2 Humble, MoveIt 2 (OMPL), ros2_control, rosbridge |
| Visualisation | Foxglove (via `foxglove_bridge`) |
| Physics simulation | Gazebo Classic (ODE) |
| Deployment | Netlify (web demo) |

## Web simulator

```bash
cd frontend && npm install && npm run dev      # http://localhost:5173
```

The whole system runs in the browser with no ROS: the arm, a table with a tote and a handover mat, rigid-body physics, a gripper that holds objects only by friction, a wrist camera and the language model. Panels show sensors, topics and plots. Try "I am thirsty", "clean the table" or "put the tennis ball in the tote".

## ROS 2 and Foxglove

The web simulator can also be viewed and driven from Foxglove. The browser page is the simulator; ROS carries its data and adds MoveIt planning.

```text
Browser simulator --roslibjs--> rosbridge (:9090) --> ROS 2 topics --> foxglove_bridge (:8765) --> Foxglove
                                                          ^
                                MoveIt move_group (plans the arm's moves, called from the simulator)
```

Checked in a GitHub Codespace (Ubuntu 22.04, ROS 2 Humble): MoveIt plans most moves, and the simulator falls back to its own planner if MoveIt does not answer.

### Connect the website to Foxglove

1. **Install (Ubuntu 22.04, once):**
   ```bash
   sudo apt install -y ros-humble-rosbridge-server ros-humble-foxglove-bridge ros-humble-moveit \
     ros-humble-moveit-simple-controller-manager ros-humble-robot-state-publisher python3-colcon-common-extensions
   cd ros2_ws && source /opt/ros/humble/setup.bash && colcon build --base-paths src/nora_bringup
   ```
   No Linux machine? The repo has a `.devcontainer` for GitHub Codespaces that sets this up.
2. **Start ROS first:**
   ```bash
   cd ros2_ws && source install/setup.bash
   ros2 launch nora_bringup sim_foxglove.launch.py scene:=$PWD/src/nora_bringup/config/scene.json
   ```
3. **Then start the simulator and open it** (keep the window visible, browsers pause hidden tabs):
   ```bash
   cd frontend && npm run dev        # open http://localhost:5173
   ```
   The page connects to `ws://localhost:9090` by itself. If you started ROS after opening the page, reload it.
4. **Connect Foxglove:** *Open connection → Foxglove WebSocket → `ws://localhost:8765`*, then *Layout → Import from file →* [foxglove/nora_foxglove_layout.json](foxglove/nora_foxglove_layout.json). The layout has a 3D view, the wrist camera, joint plots, a command box and the log.
5. **Send a command** from the layout's command panel, or:
   ```bash
   ros2 topic pub --once /nora/command std_msgs/msg/String "{data: 'I am bored'}"
   ```

In a Codespace, use VS Code's port forwarding for ports 9090, 8765 and 5173; everything else stays the same.

**Scene file:** objects on the table come from [scene.json](ros2_ws/src/nora_bringup/config/scene.json). Save it and the scene reloads within a second. Add one object live with the layout's *Add object* panel or the topic `/nora/tabletop_objects/add`.

| Topic | Direction | Content |
|---|---|---|
| `/nora/command` | to simulator | English command |
| `/joint_states`, `/tf`, `/visualization_marker_array` | from simulator | Arm pose, table, tote, mat, objects |
| `/camera/color/image_raw/compressed` (+ depth, segmentation) | from simulator | Wrist camera |
| `/nora/intent_parsed`, `/nora/pipeline`, `/nora/planned_path` | from simulator | Parsed intent, scores, planner used |
| `/apply_planning_scene`, `/plan_kinematic_path` | simulator calls MoveIt | Obstacles, then the plan request |

### ROS 2 packages

`nora_bringup` (launch files) is the one needed for Foxglove. The workspace in [ros2_ws/src](ros2_ws/src) also holds NLU, affordance scoring, orchestration, a behaviour-tree executor, a world model, perception (YOLOX), MoveIt config, ros2_control and Gazebo packages. Most of these were written without a ROS machine and are not tested yet.

## Gazebo physics

A second, ROS-only setup: Gazebo simulates the arm and objects, and standard ROS 2 interfaces move the arm. There is no web simulator in this loop, and it is the route towards a real arm.

```text
/nora/command -> arm_commander -> NLU + perception (overhead RGB-D camera) -> MoveIt
   -> /arm_controller (ros2_control) -> gazebo_ros2_control -> Gazebo physics     -> Foxglove
```

```bash
ros2 launch nora_bringup sim_gazebo.launch.py                    # headless; add gui:=true for the window
ros2 launch nora_bringup sim_gazebo.launch.py perception:=ground_truth   # skip the camera (test only)
```

How the physics is configured ([worlds/tabletop.world](ros2_ws/src/nora_gazebo/worlds/tabletop.world)):

- **Engine:** Gazebo Classic with ODE, 1 ms step (1000 Hz), real-time factor 1.
- **World:** ground, a table (surface at z = 0.45 m), the arm bolted to the table top, and an overhead depth camera (640 x 480, 55 degrees down).
- **Objects:** one shared library with the web simulator ([objectLibrary.ts](frontend/src/sim/objectLibrary.ts)). `npm run export:gazebo` generates a Gazebo model for each entry from the web meshes and physics. Friction is 1.0 on all models, because Gazebo Classic lets objects slip out of position-controlled fingers.
- **Joints:** `gazebo_ros2_control/GazeboSystem` with position-controlled joints ([ros2_control.xacro](ros2_ws/src/nora_description/urdf/ros2_control.xacro)). Swap that plugin for a real arm's driver to move to hardware.

Status: **not run yet**. Holding objects is the part most likely to need tuning. Details: [nora_gazebo README](ros2_ws/src/nora_gazebo/README.md).

## NVIDIA Isaac Sim (in development)

A `nora_isaac` package holds the plan for an Isaac Sim version: import the arm as USD, bridge joint states, TF and camera images to ROS 2 with the `omni.isaac.ros2_bridge` extension, and sync the clock. Today it is only a stub ([isaac_bridge_stub.py](ros2_ws/src/nora_isaac/scripts/isaac_bridge_stub.py)); nothing runs in Isaac yet.

## More

- Full previous README (physics checks, behaviour tree, MoveIt comparison, troubleshooting): [docs/full_readme.md](docs/full_readme.md)
- Architecture and schemas: [docs/architecture.md](docs/architecture.md), [docs/intent_schema.md](docs/intent_schema.md), [docs/roadmap.md](docs/roadmap.md)
- Web demo: https://armnora.netlify.app
