# C3 — Local preservation and qualification handoff

Use `python -m kristal_manager.operations_cli inventorier --root PATH_TO_LOCALS` and `python -m kristal_manager.operations_cli diagnostiquer --root PATH_TO_LOCALS --max 3` for a bounded batch. The latter supports V9-State-Reader only; native-only entries are not applicable, not passes. Use Framework native v11 checks separately. Catalogue and qualification history are operational metadata, not native assertions.

`python -m kristal_manager.verified_local_archive PATH_TO_WORKSPACE PATH_TO_NEW_ARCHIVE.zip` reuses export/import, verifies relative paths and content hashes, and leaves the original untouched. Report is `<archive>.verification.json`; no report means no verified backup. Stop writers, use fresh paths outside the active collection. Links/reparse points are refused. Restore name can omit a version suffix: preserve the original name from the report. No automatic deletion, movement, publishing or migration. Verify actual local filesystem metadata and external dependencies separately.

The supplied snapshot has explicitly disabled old remote/publication/migration backends. Do not re-enable them as a side effect of foundation work; C1 handles authorized distribution through the proper contracts.
