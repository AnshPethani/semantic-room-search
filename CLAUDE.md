# CLAUDE.md

Project: LLM-Grounded Semantic Object Search in a Known Floorplan (CSC 591 Advanced Robotics).

## Standing rules

- Never run commands, and never commit or push. Only create and edit files. Give me exact commands to run and wait for the output.
- docs/DESIGN_DECISIONS.md is the source of truth for design choices. Append an entry (ID, date, status, decision, why, alternatives) for every design choice you make, and never change an Agreed decision without asking me.
- src/lang_grounding must stay free of ROS imports. ROS code lives in ros/ as thin wrappers.
- API keys come from environment variables only. Never commit secrets.
- The model name is a config setting, never hardcoded.
- Few-shot prompt examples must not overlap the E1 test commands.
- Write tests with every feature, and give me the command to run them. Do not claim a task is done until I have pasted passing results.
- Do only what the current prompt asks. Flag anything extra instead of adding it.

## Layout

- src/lang_grounding/: pure Python package (no ROS)
- tests/: pytest tests
- docs/: design docs (DESIGN_DECISIONS.md)
- data/: scene graph and other data files
- configs/: configuration files
- ros/: ROS 2 packages: house_sim (simulation, Nav2, objects), semantic_msgs (shared interfaces) and lang_grounding_ros (the thin /ground_command, oracle_detector and task_manager nodes; no logic in the node files: the oracle detector's is src/lang_grounding/oracle_detector.py, the trial loop's is lang_grounding_ros/trial.py, which reuses house_sim's room_order.py and touch_target.py instead of rewriting them). Setup and run: docs/ROS.md. They are built in a ROS 2 Jazzy environment of their own, not in the .venv (Ansh: pixi on the Mac, run from ~/Desktop/sem3/Robotics/ros_sim with `pixi run bash -c "source install/setup.bash && ..."`; Kristika: apt ROS 2 in WSL); the ROS-free parts are tested in tests/test_ros_node.py, tests/test_oracle_detector.py and tests/test_task_manager.py.
