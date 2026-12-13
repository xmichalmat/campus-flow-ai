# Packaging report

The HTTP backend and Phase 6.8 are the final integrated implementation. Earlier phase Python modules are retained conservatively for transitive engine, solver, provider, validation, checkpoint and CLI dependencies. The Phase 6.4 synthetic demo and schemas are retained as regression fixtures, not as historical experiment output. The bundled HTTP templates and JSON resources are installed as a package; setuptools metadata was updated only for those resources. Runtime dependencies are unchanged.

The private MENDELU grant requires separately authorized files and is unavailable from this package alone. Historical tests not included may depend on private data or experimental evidence. The smoke driver requires live Ollama and a writable `report-evidence-backend-integration` directory. Extracting into a branch can overwrite paths such as README.md, .gitignore, pyproject.toml, src, tests and docs: compare inventories and back up or resolve overlaps first.

The HTTP test and smoke driver use bundled synthetic fixtures under `tests/fixtures`; their original evidence-directory paths were changed in the distribution only. No project license file was found in the supplied directory, so no license is asserted here. The optional phase64 verification helpers are included for regression tests; their benchmark campaign and generated evidence are not included.
