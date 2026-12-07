FROM python:3.12-slim
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY backend/THIRD_PARTY_LICENSE_ai-manus.txt .
# arbitrary UID (OpenShift): group 0 writable data dir
RUN mkdir -p /data && chgrp -R 0 /data /app && chmod -R g=u /data /app
ENV DATA_DIR=/data
USER 1001
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
