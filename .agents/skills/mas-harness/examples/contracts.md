# Output Contracts & Pass/Fail Examples (`mas-harness`)

## 1. PM Tickets JSON

### PASS
```json
[
  {
    "id": "T1",
    "title": "Add health endpoint",
    "owner": "backend",
    "depends_on": [],
    "files": ["src/mas/web/server.py"],
    "description": "Expose GET /health returning {\"status\":\"ok\"}."
  },
  {
    "id": "T2",
    "title": "Render status badge",
    "owner": "frontend",
    "depends_on": [],
    "files": ["src/mas/web/static/index.html"],
    "description": "Poll GET /health per Architect contract and show status pill."
  }
]
```

### FAIL (Rejected by `validate_tickets.py`)
```json
[
  {
    "id": "T1",
    "title": "Edit server",
    "owner": "backend",
    "depends_on": [],
    "files": ["src/mas/web/server.py"],
    "description": "Change route A"
  },
  {
    "id": "T2",
    "title": "Also edit server in same wave",
    "owner": "coder",
    "depends_on": [],
    "files": ["src/mas/web/server.py", ".env"],
    "description": "Collision in wave 1 + forbidden .env path"
  }
]
```

---

## 2. Implementation / QA Worker Report

### PASS (Zero-Trust Evidence)
```text
TICKET: T1
FILES: src/mas/web/server.py
CHECKS:
- `uv run pytest tests/test_web.py` -> exit 0 (4 passed)
NOTES: Implemented GET /health matching Architect schema.
```

### FAIL (Rejected by Coordinator — missing evidence)
```text
Done! Added the health endpoint and everything looks good.
```

---

## 3. Reviewer Audit Report

### PASS (`APPROVED`)
```text
AUDIT:
- Requirements: PASS (GET /health returns 200 {"status":"ok"})
- Contracts: PASS (matches Architect response schema)
- Scope: PASS (`check_scope.py` exit 0, no unowned files)
- Edge Cases: PASS (handles method not allowed cleanly)
- Security/Secrets: PASS (`check_scope.py --check-secrets` exit 0, no hardcoded secrets)
- Tests/Lint: PASS (`uv run pytest` -> exit 0, 18 passed)
STATUS: APPROVED
```

### PASS (`CHANGES_REQUIRED` — actionable defects)
```text
AUDIT:
- Requirements: PASS
- Contracts: FAIL (returns {"ok": true} instead of {"status": "ok"})
- Scope: FAIL (modified unowned file `src/mas/cli.py`)
- Edge Cases: PASS
- Security/Secrets: PASS
- Tests/Lint: FAIL (`uv run pytest` -> exit 1, 1 failed: test_health_contract)
DEFECTS:
- src/mas/web/server.py:42 -> response key mismatch (`ok` vs `status`)
- src/mas/cli.py:1 -> out-of-scope modification, revert
STATUS: CHANGES_REQUIRED
```

---

## 4. Security Reviewer Audit Report

### PASS (`SECURITY: PASS`)
```text
SECURITY_AUDIT:
- Secrets: PASS (`check_scope.py --check-secrets` -> exit 0)
- Auth/Authz: PASS (admin routes verify JWT role claim)
- Injection/Input: PASS (parameterized queries + Pydantic validation)
- Deps/Config: PASS (no wildcard CORS, debug disabled)
SECURITY: PASS
```

### FAIL (`SECURITY: FAIL`)
```text
SECURITY_AUDIT:
- Secrets: PASS (`check_scope.py --check-secrets` -> exit 0)
- Auth/Authz: FAIL (DELETE /users/{id} missing auth dependency)
- Injection/Input: FAIL (raw f-string SQL query)
- Deps/Config: PASS
FINDINGS:
- [CRITICAL] src/api/users.py:58 -> unauthenticated delete endpoint; add `Depends(require_admin)`
- [CRITICAL] src/db/repo.py:31 -> SQL injection via f-string; use bound parameter
SECURITY: FAIL
```
