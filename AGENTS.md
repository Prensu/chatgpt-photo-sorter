# ChatGPT Photo Sorter

- Set up with `./setup.sh` and launch with `./start.sh`. Use `./start.sh --demo` for a simulated camera roll. The dashboard runs on loopback.
- Copy mode is the default and leaves original media intact. Move mode and conversion require explicit user consent, a durable journal, verified file content, a separate destination (or the identical source root in explicit in-place mode) and no overwrites. In-place mode skips existing category/review folders and blocks repeat moves while a journal is active. Use system Trash only on explicit request. Never permanently delete media as a test.
- Explain that real sorts send preview grids and folder rules to OpenAI and use the user's Codex allowance. Let the user select their files and confirm in the dashboard. Never run a live sort on private files as a test.
- Keep runtime data, exports, keys and login files out of Git. Use `codex login` for ChatGPT authentication.
- Run `.venv/bin/python -m unittest discover -s tests -v` after changing the pipeline. For UI changes, see the optional browser smoke test in the README.
