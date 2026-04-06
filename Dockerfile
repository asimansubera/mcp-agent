FROM python:3.12-slim

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy source
COPY server/ ./server/
COPY agent/  ./agent/

# Workspace and DB live here inside the container
ENV MCP_WORKSPACE=/app/workspace
ENV MCP_DB_PATH=/app/workspace/data.db

RUN mkdir -p /app/workspace

# Default: run the agentic demo (override with docker run <image> python client/client.py)
CMD ["python", "agent/agent.py"]