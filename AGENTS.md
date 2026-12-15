# ChatGPT Photo Sorter

- Set up with `./setup.sh` and launch with `./start.sh`. Use `./start.sh --demo` for a simulated camera roll. The dashboard runs on loopback.
- Never move, rename or delete original media. Export into a separate empty folder. Leave previous copies intact.
- Explain that real sorts send preview grids and folder rules to OpenAI and use the user's Codex allowance. Let the user select their files and confirm in the dashboard. Never run a live sort on private files as a test.
- Keep runtime data, exports, keys and login files out of Git. Use `codex login` for ChatGPT authentication.
- Run `.venv/bin/python -m unittest discover -s tests -v` after changing the pipeline. For UI changes, see the optional browser smoke test in the README.
