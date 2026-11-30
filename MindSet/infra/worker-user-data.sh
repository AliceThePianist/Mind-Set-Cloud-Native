#!/bin/bash
set -euo pipefail
# Solo para una EC2 worker nueva, sin claves ni datos del manager.
dnf install -y docker python3
systemctl enable --now docker
usermod -aG docker ec2-user
printf 'Preparacion base de worker MindSet completada.\n' > /var/log/mindset-worker-preparado.log
# El token privado y la union a Swarm se realizan por el operador segun Docker_Swarm.md.
