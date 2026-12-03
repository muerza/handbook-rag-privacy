# demo

- `demo.mp4`: an 86-second recording of the 9 scenes of `run_demo.ps1` (no audio, 1280 px wide, compressed with ffmpeg to keep the repo small).
- `run_demo.ps1`: the 9 scenes, with a title and a pause before each one. Run it from the repo root with `powershell -ExecutionPolicy Bypass -File demo\run_demo.ps1` (Windows PowerShell 5.1 or PowerShell 7, needs Docker Desktop). `-PauseSeconds 0` runs it without pauses.
