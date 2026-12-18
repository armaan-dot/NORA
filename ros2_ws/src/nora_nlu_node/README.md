# nora_nlu_node

ROS 2 node that converts natural-language text commands into structured **Intent** messages for the NORA robotic arm pipeline.

## Architecture

```
Voice / Text Input
       │
       ▼
 ┌─────────────┐    ParseCommand srv    ┌──────────────────┐
 │  NLU Client │ ──────────────────────▶│   NLUNode        │
 └─────────────┘                        │                  │
                                        │  LocalMLParser   │
                                        └────────┬─────────┘
                                                 │ /nora/intent  (Intent msg)
                                                 ▼
                                        Downstream nodes
```

## Model

The node uses a small trained classifier plus rules. It runs offline and does not
call an LLM. At startup it loads `ml/models/nora_nlu_model.json`; set `model_path`
to use a different model JSON file.

## Building

```bash
colcon build --packages-select nora_nlu_node
source install/setup.bash
```

## Running

```bash
ros2 run nora_nlu_node nora_nlu_node \
  --ros-args -p model_path:=/path/to/nora_nlu_model.json
```

## Parameters

| Parameter | Type | Default | Description |
|---|---|---|---|
| `model_path` | string | `""` | Path to a model JSON file. If empty, finds `ml/models/nora_nlu_model.json` |
| `confidence_threshold` | float | `0.5` | Log warning if confidence is below this |

## Topics & Services

| Name | Type | Direction |
|---|---|---|
| `/nora/intent` | `nora_interfaces/msg/Intent` | Publish |
| `/nora/parse_command` | `nora_interfaces/srv/ParseCommand` | Service |

## TODOs

- [ ] **TODO(nora):** Add model warm-up and GPU/device parameters.
- [ ] **TODO(nora):** Add Whisper ASR node that feeds transcribed text into this service.
