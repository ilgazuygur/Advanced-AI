# Advanced AI

Projects from the Advanced AI Concepts class at Hisar School, taught by Sedat Yalçın.

## Duckietown

A robot car with three distance sensors and no camera. A separate server runs a trained PPO model and sends the robot its drive commands over Wi-Fi, 20 times a second.

**Project owners:** Doruk Ersoy, Ilgaz Uygur

**Status:** working. The robot is driven by the server and avoids obstacles on the field.

| Start here | What you'll find |
|---|---|
| [Overview and setup](Duckietown/README.md) | Goal, system design, how to run it, results |
| [Architecture](Duckietown/docs/ARCHITECTURE.md) | Control cycle, timing, failure modes, design decisions |
| [Hardware](Duckietown/docs/HARDWARE.md) | Motors, sensors, wiring |
| [Server](Duckietown/docs/SERVER.md) | Protocol and safety rules |
| [Training](Duckietown/docs/TRAINING.md) | How the model was trained |
| [Testing and problems](Duckietown/docs/TESTING_AND_PROBLEMS.md) | What went wrong and how we fixed it |

## Repository layout

```
Advanced-AI/
└── Duckietown/
    ├── robot/       code that runs on the car
    ├── server/      the shared brain and the final model
    ├── training/    simulator and training scripts
    ├── pai_gym/     course simulator
    ├── pai_robot/   course robot library
    ├── design/      calibration values
    └── docs/        full documentation
```
