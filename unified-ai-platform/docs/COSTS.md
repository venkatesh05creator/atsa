# Costs & Resource Inventory

## Development & Runtime Budget
- **Target Budget**: ₹0
- **Actual Infrastructure Spend**: ₹0 (no paid cloud hosting, no paid databases, no mandatory paid AI provider).
- **Local Storage**: SQLite (`storage/migrations/001_memory.sql`) via Python 3.11 stdlib.
- **OCR**: Windows 11 built-in WinRT OCR (`Windows.Media.Ocr`) — ₹0, zero external model downloads.
- **AI Providers**: Provider-independent `ModelRouter` (`services/model-router/`) supports free-tier-first selection, quota tracking, and context-preserving fallback. Paid providers are strictly optional and user-configured.
