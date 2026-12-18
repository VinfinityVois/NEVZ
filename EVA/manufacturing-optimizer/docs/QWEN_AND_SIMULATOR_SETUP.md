# NEVZ: live simulation and Qwen setup

## Live production simulator

The administrator-only page **Симулятор производства** runs an in-memory copy of the current plan. It does not update SQLite operation statuses, actual dates, or the published plan.

Run the backend against the isolated demo DB as described in `python-backend/scripts/README_DEMO.md`, then open the simulator tab in Electron.

Controls: 1× / 10× / 60× / 600× virtual time; start, pause, resume, stop, and manual step; post failure, brigade unavailability, material delay, and operation-duration increase; live operation/resource/event views.

The current simulator uses a continuous virtual clock. It enforces predecessor completion and exclusive use of a post/brigade, and pauses active work during post/brigade outages. Shift templates, breaks, maintenance calendars, and live equipment telemetry are not yet wired into this first simulator version.

## Local Qwen through Ollama (recommended first test)

1. Install Ollama for Windows.
2. In PowerShell, download a Qwen model:

   ```powershell
   ollama pull qwen3.5:4b
   ```

3. Make sure Ollama is running and exposes its OpenAI-compatible API at `http://127.0.0.1:11434/v1`.
4. In the same PowerShell window used to start NEVZ backend:

   ```powershell
   $env:NEVZ_QWEN_PROVIDER = "ollama"
   $env:NEVZ_QWEN_MODEL = "qwen3.5:4b"
   $env:NEVZ_QWEN_BASE_URL = "http://127.0.0.1:11434/v1"
   ```

5. Start the backend, open **AI Оптимизация**, and check the Qwen connection status.

A smaller model such as `qwen3.5:4b` is a practical first integration target; larger variants require more memory and compute.

## Alibaba Cloud Model Studio

Set the provider, region-specific OpenAI-compatible endpoint, model, and API key:

```powershell
$env:NEVZ_QWEN_PROVIDER = "dashscope"
$env:NEVZ_QWEN_BASE_URL = "https://<WorkspaceId>.eu-central-1.maas.aliyuncs.com/compatible-mode/v1"
$env:NEVZ_QWEN_MODEL = "qwen3.5-flash"
$env:NEVZ_QWEN_API_KEY = "<your-api-key>"
```

Use the endpoint and API key from the same Model Studio region. Do not put API keys in renderer files, source control, or screenshots.

## Scope and safety

Qwen currently receives a compact read-only production context (operation statuses, post distribution, brigade summary, and simulation summary). It can explain and recommend; it cannot change the database, edit assignments, or publish a plan. The AI response is not a substitute for the deterministic scheduler or the ML delay model.

Demo data remains synthetic and must not be reported as actual NEVZ production statistics.