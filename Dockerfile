FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8080
WORKDIR /app
COPY requirements-production.lock ./
RUN pip install --no-cache-dir -r requirements-production.lock \
    && groupadd --gid 10001 app && useradd --uid 10001 --gid app --no-create-home app
COPY pyproject.toml README.md ./
COPY src ./src
COPY database ./database
RUN pip install --no-cache-dir --no-deps .
USER app
EXPOSE 8080
CMD ["python", "-m", "exchange_rates.api.serve"]
