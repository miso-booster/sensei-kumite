# Publishing Sensei Kumite

1. Update the version in `pyproject.toml` and refresh `uv.lock` with `uv lock`.
2. Add the release notes to `CHANGELOG.md`.
3. Run the local checks:

   ```bash
   ruff check .
   mypy
   pytest -q
   python -m build
   twine check dist/*
   ```

4. Commit and tag the release using the same version, for example `v0.1.0`.
5. Create a GitHub release from that tag.

The `Publish to PyPI` workflow builds and uploads the release with PyPI trusted publishing. Before the first release, create a `pypi` environment in the GitHub repository and configure this repository as a trusted publisher in the PyPI project settings.
