FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY sousbois sousbois
RUN pip install --no-cache-dir .
COPY data data
RUN useradd -m agent && mkdir /donnees && chown agent /donnees
USER agent
ENV SOUSBOIS_DONNEES=/donnees SOUSBOIS_DEMO=/app/data/demo SOUSBOIS_HOTE=0.0.0.0
EXPOSE 8000
CMD ["python", "-m", "sousbois.serveur"]
