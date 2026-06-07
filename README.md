# tg-agent

Телеграм-бот, работающий как агент поверх Anthropic API: режим чата с памятью
диалога (SQLite), системным промптом, потоковым выводом ответа (streaming)
и инструментами — локальными (время, калькулятор) и веб-поиском.

## Установка

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # macOS/Linux
pip install -r requirements.txt
```

## Настройка

Скопируй `.env.example` в `.env` и заполни:

- `TELEGRAM_BOT_TOKEN` — токен от @BotFather.
- `ANTHROPIC_API_KEY` — ключ из console.anthropic.com.
- (опц.) `ANTHROPIC_BASE_URL` — кастомный endpoint (прокси / gateway);
  пусто = `api.anthropic.com`.
- (опц.) `ANTHROPIC_MODEL`, `MAX_HISTORY_MESSAGES`, `SYSTEM_PROMPT`.

## Запуск

```bash
python bot.py
```

## Команды

- `/start` — приветствие.
- `/reset` — очистить историю диалога.
- любое текстовое сообщение — отправляется агенту.

## Структура

- `bot.py` — точка входа, обработчики Telegram, потоковый агентный цикл
  (streaming + tool use + обработка `pause_turn` для серверных инструментов).
- `db.py` — хранение истории диалога в SQLite (`chat_history.db`).
- `tools.py` — инструменты агента: клиентские (`TOOLS`: время, калькулятор)
  и серверные (`SERVER_TOOLS`: веб-поиск). Добавляй свои здесь.

## Инструменты

- **Клиентские** (выполняются ботом): время, калькулятор. Добавь схему в
  `TOOLS` и функцию-обработчик в `TOOL_HANDLERS` (принимает dict, возвращает
  строку).
- **Серверный веб-поиск**: `web_search` выполняется на стороне Anthropic,
  обработчик не нужен. Веб-поиск тарифицируется отдельно по прайсу Anthropic.
