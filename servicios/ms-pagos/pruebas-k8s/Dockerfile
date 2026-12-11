# Imagen SOLO de pruebas en kind (simuladores y generador de carga). No se despliega en producción.
FROM python:3.13-slim
RUN pip install --no-cache-dir "fastapi==0.162.*" "uvicorn==0.54.*" "pyjwt[crypto]==2.15.*" "locust==2.48.*" "httpx==0.28.*" \
 && useradd -u 10001 -m -s /usr/sbin/nologin andino
WORKDIR /pruebas
COPY pruebas-k8s/simuladores.py pruebas-k8s/sonda_circuito.py carga/locustfile.py ./
USER 10001
ENV PYTHONUNBUFFERED=1
CMD ["python", "simuladores.py"]
