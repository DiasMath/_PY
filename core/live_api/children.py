"""Read-only SQL tables derived from arrays of objects in an API response."""

import re

import pandas as pd


def _combined_schema(node: dict, depth: int = 0) -> dict:
    if not isinstance(node, dict) or depth > 8:
        return {}
    properties = dict(node.get("properties") or {})
    for part in node.get("allOf") or []:
        combined = _combined_schema(part, depth + 1)
        properties.update(combined.get("properties") or {})
    return {**node, "type": node.get("type") or ("object" if properties else None), "properties": properties}


def _records_schema(schema: dict, data_path: str | None) -> dict:
    node = schema
    for part in (data_path or "").split("."):
        if not part:
            continue
        node = _combined_schema(node)
        if node.get("type") == "array":
            node = node.get("items") or {}
        node = (node.get("properties") or {}).get(part) or {}
    node = _combined_schema(node)
    return _combined_schema(node.get("items") or {}) if node.get("type") == "array" else node


def child_tables(source: dict) -> list[dict]:
    operations = {op["operation_id"]: op for op in source["operations"]}
    names = {dataset["name"].lower() for dataset in source["datasets"]}
    result = []
    for dataset in source["datasets"]:
        op = operations.get(dataset["operation_id"])
        if not op:
            continue
        record = _records_schema(op.get("response_schema") or {}, dataset.get("data_path"))
        for field, definition in (record.get("properties") or {}).items():
            if not isinstance(definition, dict) or definition.get("type") != "array":
                continue
            item = _combined_schema(definition.get("items") or {})
            if item.get("type") != "object":
                continue
            slug = re.sub(r"[^A-Za-z0-9_]", "_", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", field)).strip("_").lower()
            if not slug:
                continue
            base = f"{dataset['name']}_{slug}"
            name = base
            suffix = 2
            while name.lower() in names:
                name = f"{base}_{suffix}"
                suffix += 1
            names.add(name.lower())
            properties = item.get("properties") or {}
            columns = [{"name": "parent_id", "type": "VARCHAR"}, {"name": "_parent_row", "type": "BIGINT"}]
            columns.extend({"name": key, "type": value.get("type", "JSON").upper()}
                           for key, value in properties.items() if isinstance(value, dict) and key not in {"parent_id", "_parent_row"})
            existing = {column["name"] for column in columns}
            for parameter in op["parameters"]:
                if parameter["in"] not in {"path", "query"}:
                    continue
                parameter_name = f"param_{parameter['name']}" if parameter.get("type") == "array" else parameter["name"]
                if parameter_name not in existing:
                    columns.append({"name": parameter_name, "type": (parameter.get("type") or "VARCHAR").upper()})
                    existing.add(parameter_name)
            result.append({"name": name, "parent_dataset": dataset["name"], "field": field, "columns": columns})
    return result


def declared_columns(source: dict, dataset: dict) -> tuple[set[str], bool]:
    op = next(op for op in source["operations"] if op["operation_id"] == dataset["operation_id"])
    record = _records_schema(op.get("response_schema") or {}, dataset.get("data_path"))
    result: set[str] = set()

    def visit(node: dict, prefix: str) -> None:
        node = _combined_schema(node)
        properties = node.get("properties") or {}
        if node.get("type") == "object" and properties:
            for name, value in properties.items():
                if isinstance(value, dict):
                    visit(value, f"{prefix}_{name}" if prefix else name)
        elif prefix:
            result.add(prefix)

    visit(record, "")
    for parameter in op["parameters"]:
        if parameter["in"] in {"path", "query"}:
            result.add(f"param_{parameter['name']}" if parameter.get("type") == "array" else parameter["name"])
    return result, bool(record.get("additionalProperties"))


def child_frame(parent: pd.DataFrame, child: dict, row_offset: int = 0) -> pd.DataFrame:
    columns = [column["name"] for column in child["columns"]]
    field = child["field"]
    if field not in parent.columns:
        return pd.DataFrame(columns=columns)
    values = parent[field].tolist()
    parent_ids = parent["id"].tolist() if "id" in parent.columns else [None] * len(parent)
    inherited = {name: parent[name].tolist() for name in columns if name in parent.columns and name not in {"parent_id", "_parent_row", field, "id"}}
    rows = []
    for parent_row, (parent_id, items) in enumerate(zip(parent_ids, values)):
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, dict):
                rows.append({"parent_id": parent_id, "_parent_row": row_offset + parent_row,
                             **{name: values[parent_row] for name, values in inherited.items()}, **{
                    key: value for key, value in item.items() if key not in {"parent_id", "_parent_row"}
                }})
    if not rows:
        return pd.DataFrame(columns=columns)
    frame = pd.json_normalize(rows, sep="_")
    for name in columns:
        if name not in frame.columns:
            frame[name] = None
    return frame
