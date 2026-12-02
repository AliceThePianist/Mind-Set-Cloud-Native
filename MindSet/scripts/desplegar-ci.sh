#!/usr/bin/env bash
set -euo pipefail
set +x
umask 077

[[ "${GITHUB_REPOSITORY:-}" == AliceThePianist/Mind-Set-Cloud-Native ]]
[[ "${GITHUB_REF:-}" == refs/heads/features/ci-cd ]]
[[ "${GITHUB_ACTOR:-}" == AliceThePianist ]]
[[ "${GITHUB_EVENT_NAME:-}" == push || "${GITHUB_EVENT_NAME:-}" == workflow_dispatch ]]
[[ "${GITHUB_SHA:-}" =~ ^[0-9a-f]{40}$ ]]
[[ "${GITHUB_RUN_ID:-}" =~ ^[0-9]+$ && "${GITHUB_RUN_ATTEMPT:-}" =~ ^[0-9]+$ ]]
: "${EC2_HOST:?Configurar host EC2 en el environment protegido}"
: "${SSH_PRIVATE_KEY:?Configurar clave SSH privada en el environment}"
: "${SSH_KNOWN_HOSTS:?Verificar y configurar la clave publica del servidor}"

temporal=$(mktemp -d "$RUNNER_TEMP/mindset-ssh.XXXXXX")
trap 'rm -f "$temporal/clave" "$temporal/known_hosts"; rmdir "$temporal"' EXIT
printf '%s\n' "$SSH_PRIVATE_KEY" > "$temporal/clave"
printf '%s\n' "$SSH_KNOWN_HOSTS" > "$temporal/known_hosts"
chmod 600 "$temporal/clave" "$temporal/known_hosts"
opciones=(-i "$temporal/clave" -o BatchMode=yes -o IdentitiesOnly=yes
  -o StrictHostKeyChecking=yes -o "UserKnownHostsFile=$temporal/known_hosts" -o ConnectTimeout=15
  -o ServerAliveInterval=15 -o ServerAliveCountMax=3)
destino="/home/ec2-user/mindset-releases/${GITHUB_SHA}-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
ssh "${opciones[@]}" "ec2-user@$EC2_HOST" "install -d -m 700 '$destino'"
scp "${opciones[@]}" release.json MindSet/scripts/ci_cd.py "ec2-user@$EC2_HOST:$destino/"
ssh "${opciones[@]}" "ec2-user@$EC2_HOST" \
  "flock -n /home/ec2-user/.mindset-ci.lock python3 -B '$destino/ci_cd.py' desplegar --manifest '$destino/release.json' --respaldo-dir /home/ec2-user/mindset-respaldos --ejecucion '${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}'"
printf 'Despliegue verificado del commit %s en EC2.\n' "$GITHUB_SHA" >> "$GITHUB_STEP_SUMMARY"
