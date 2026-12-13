from .contract import SandboxResult


class UnavailableSandbox:
    def run(
        self, workdir: str, cmd: list[str], timeout_sec: int, env: dict | None = None
    ) -> SandboxResult:
        raise RuntimeError("Sandbox isolation is unavailable.")

    def available(self) -> bool:
        return False

    def isolation_info(self) -> dict:
        return {"available": False, "reason": "No sandbox runner configured."}
