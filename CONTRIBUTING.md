# Contributing

Report the expected frame count, declared rational FPS, FFmpeg version and a minimal redacted manifest. Prefer the included fixture over private footage. Run `python -m unittest discover -v` for changes. New preview features should compare actual decoded output against the plan; new solver changes should still agree with independent brute force. Do not add telemetry, automatic provider submissions or implicit retiming.
