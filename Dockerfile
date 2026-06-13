FROM python:3.11-slim

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application files
COPY app.py .
COPY codex_reset/ codex_reset/
COPY static/ static/
COPY templates/ templates/

# Create data and log directories
RUN mkdir -p /app/data /app/logs

# Expose port
EXPOSE 5300

# Environment variables (override with -e flag or docker-compose.yml)
ENV ADMIN_USERNAME=admin
ENV ADMIN_PASSWORD=change_me_in_production
ENV OAUTH_REDIRECT_URI=http://localhost:5300/oauth/callback
ENV CHATGPT_PROXY=""
ENV LOG_LEVEL=INFO
ENV LOG_FILE=/app/logs/codex-reset.log
ENV RESET_QUEUE_AUTOSTART=1
ENV RESET_QUEUE_POLL_SECONDS=1

# Run application
CMD ["gunicorn", "--workers", "2", "--threads", "4", "--bind", "0.0.0.0:5300", "app:create_app()"]
