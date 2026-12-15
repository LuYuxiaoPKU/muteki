ARG BASE_IMAGE=muteki-worker-slim-base:latest
FROM ${BASE_IMAGE}

USER root
COPY entrypoint.py /opt/muteki/arena-harness/entrypoint.py
COPY arena_ctl.py /opt/muteki/arena-harness/arena_ctl.py
COPY swarm_ctl.py /opt/muteki/arena-harness/swarm_ctl.py
COPY AGENTS.md /opt/muteki/arena-harness/AGENTS.md
RUN chmod 0755 /opt/muteki/arena-harness/entrypoint.py /opt/muteki/arena-harness/arena_ctl.py /opt/muteki/arena-harness/swarm_ctl.py && \
    ln -sfn /opt/muteki/arena-harness/arena_ctl.py /usr/local/bin/arena-ctl && \
    ln -sfn /opt/muteki/arena-harness/swarm_ctl.py /usr/local/bin/swarm-ctl && \
    python3 -m py_compile /opt/muteki/arena-harness/entrypoint.py /opt/muteki/arena-harness/arena_ctl.py /opt/muteki/arena-harness/swarm_ctl.py

ENV PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    LANG=C.UTF-8 \
    DEBIAN_FRONTEND=noninteractive \
    TZ=Asia/Shanghai \
    PYTHONUNBUFFERED=1 \
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 \
    PI_KERNEL_RAG_INDEXES=/home/kali/knowledge/index.sqlite:/home/kali/knowledge/project-kb.sqlite \
    PI_OFFLINE=1 \
    PI_SKIP_VERSION_CHECK=1
WORKDIR /home/kali/workspace
ENTRYPOINT ["python3", "/opt/muteki/arena-harness/entrypoint.py"]
