"""Advisory checks for the runtime case; never infer a scientific answer."""


def names(value):
    if isinstance(value, dict):
        return list(value)
    if isinstance(value, list):
        return [name for i in value for name in
                [i if isinstance(i, str) else i.get("name", i.get("field")) if isinstance(i, dict) else None]
                if isinstance(name, str) and name]
    return []


def required(contract):
    if isinstance(contract, dict):
        for key in ("required", "required_fields", "required_keys", "fields", "result_fields", "properties"):
            if isinstance(contract.get(key), (list, dict)):
                return names(contract[key]), "declared:" + key
        for key in ("result.json", "result_json", "schema", "json_schema"):
            if key in contract:
                return required(contract[key])
        return list(contract), "review keys manually"
    return names(contract), "review list or prose manually"


def check(case, answer):
    if not isinstance(answer, dict):
        raise ValueError("result must be a JSON object")
    contract = case.get("output_contract", {})
    fields, detection = required(contract)
    errors = []
    if case.get("case_id") is not None and case["case_id"] != answer.get("case_id"):
        errors.append("wrong case_id")

    def visit(value, schema, path):
        if not isinstance(schema, dict):
            return
        t = schema.get("type")
        types = {"object": dict, "array": list, "string": str, "boolean": bool,
                 "number": (float, int), "integer": int, "null": type(None)}
        if isinstance(t, str) and t in types and (not isinstance(value, types[t]) or (
                t in ("integer", "number") and isinstance(value, bool))):
            errors.append(f"{path} expected {t}")
            return
        if isinstance(schema.get("enum"), list) and value not in schema["enum"]:
            errors.append(path + " outside enum")
        if isinstance(value, list):
            for i, x in enumerate(value):
                visit(x, schema.get("items"), f"{path}[{i}]")
        if isinstance(value, dict):
            props = schema.get("properties", {})
            if isinstance(schema.get("required"), list):
                for k in names(schema["required"]):
                    if k not in value:
                        errors.append(f"{path}.{k} missing")
            if isinstance(props, dict):
                for k in value:
                    if k in props:
                        visit(value[k], props[k], f"{path}.{k}")
                    elif schema.get("additionalProperties") is False:
                        errors.append(f"{path}.{k} additional property")

    if isinstance(contract, dict):
        schema = next((contract[k] for k in ("result.json", "result_json", "schema", "json_schema")
                       if isinstance(contract.get(k), dict)), contract)
        visit(answer, schema, "$")
    return {"case_id": answer.get("case_id"), "detection": detection, "field_hints": fields,
            "missing_hints": [f for f in fields if f not in answer],
            "null_or_empty_hints": [f for f in fields if f in answer and answer[f] in (None, "", [], {})],
            "schema_errors": errors, "manual_review": "Confirm actual workorder, evidence, types and files."}
