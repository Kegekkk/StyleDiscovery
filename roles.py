"""Shared character selection rules for SnapRef Simple v3 and Moss v4."""
import json


class SelectionError(ValueError):
    pass


def references(params):
    """Reference 0 is the original portrait. v1.0 jobs keep that exact meaning."""
    if params.get("character_refs"):
        return params["character_refs"]
    if params.get("character_id"):
        return [dict(character_id=params["character_id"], ref_id=0, strength=params.get("character_strength", 1.0))]
    return []


def check_selection(refs, moss, styles=1):
    people = {r["character_id"] for r in refs}
    if len(refs) + styles > 8:
        raise SelectionError(f"角色图与画风图合计最多 8 张，当前为 {len(refs)} + {styles} 张")
    if len({(r["character_id"], r["ref_id"]) for r in refs}) != len(refs):
        raise SelectionError("请勿重复选择同一张角色图")
    if len(people) > 1:
        if len(refs) != len(people):
            raise SelectionError("多人模式下每位角色只能选一张参考图")
        if not moss and len(people) > 2:
            raise SelectionError("Anima 最多同时参考两位角色")
        if any(r["strength"] == 0 for r in refs):
            raise SelectionError("多人模式的每位角色强度需大于 0")
    return len(people) > 1


def clear_references(db, schemas, ids, ref_id=None):
    """Check queued/running jobs before removing any part of a shared selection."""
    def includes(params):
        return any(r["character_id"] in ids and (ref_id is None or r["ref_id"] == ref_id)
                   for r in references(params))

    for schema in schemas:
        jobs = db.execute(f"SELECT params FROM {schema}runs WHERE status IN ('queued','running')")
        if any(includes(json.loads(row[0])) for row in jobs):
            raise SelectionError("角色参考图正在排队或生成，请等待完成或取消排队")
        defaults = db.execute(f"SELECT value FROM {schema}settings WHERE key='defaults'").fetchone()[0]
        if includes(json.loads(defaults)):
            # Deletion clears the active combination, not its saved prompt pair.
            row = db.execute(f"SELECT value FROM {schema}settings WHERE key='prompt_defaults'").fetchone()
            params = json.loads(defaults)
            for field in ("character_id", "character_strength", "character_refs"):
                params.pop(field, None)
            params.update(json.loads(row[0])["0"])
            db.execute(f"UPDATE {schema}settings SET value=? WHERE key='defaults'", (json.dumps(params),))
