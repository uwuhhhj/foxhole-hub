#!/usr/bin/env bash
# 在服务器本地使用受信任的 Compose 配置，Release 只提供镜像。
set -euo pipefail
umask 077
root=${HUB_ROOT:-/opt/foxhole-hub}
repo=${HUB_REPOSITORY:-uwuhhhj/foxhole-hub}
here=$(dirname "$(readlink -f "$0")")
cmd=${1:-status}
mkdir -p "$root"/{backups,releases}
root=$(realpath "$root")
exec 9>"$root/deploy.lock"
flock -w 120 9
if [[ ( "$cmd" == install || "$cmd" == prepare ) && ! -e "$root/.env" ]]; then
    db_password=$(openssl rand -hex 32)
    app_password=$(openssl rand -hex 32)
    printf 'POSTGRES_PASSWORD=%s\nAPP_PASSWORD=%s\nHUB_BRAND=Foxhole Hub\nHUB_REGIMENT=HQ\n' \
        "$db_password" "$app_password" > "$root/.env"
    unset db_password app_password
fi
test -s "$root/.env"
active=
if [[ -L "$root/current" ]]; then
    active=$(basename "$(readlink -f "$root/current")")
    [[ "$active" =~ ^[a-f0-9]{40}$ ]]
fi
export RELEASE=$active

compose() {
    docker compose -p foxhole-hub --env-file "$root/.env" -f "$here/compose.yaml" "$@"
}
db() {
    compose exec -T postgres "$@"
}
maintenance() {
    compose run --no-deps --rm -T maintenance "$@"
}
backup() {
    local file
    file="$root/backups/$1-$(date -u +%Y%m%dT%H%M%SZ).dump"
    db pg_dump -U foxhole_owner -d foxhole -Fc --no-acl > "$file.part" </dev/null
    db pg_restore --list < "$file.part" > /dev/null
    mv -T "$file.part" "$file"
    echo "已备份 $file"
}
start_apps() {
    compose up -d --no-deps --no-build --wait --wait-timeout 120 api web </dev/null &&
        curl -fsS --max-time 10 http://127.0.0.1:18100/api/health >/dev/null &&
        curl -fsS --max-time 10 http://127.0.0.1:18101/ >/dev/null
}
activate() {
    if ! start_apps; then
        echo "新容器未通过健康检查" >&2
        if [[ -n "$active" && "$active" != "$RELEASE" ]]; then
            RELEASE=$active
            start_apps
            echo "已恢复应用镜像 $active" >&2
        fi
        exit 1
    fi
    if [[ -n "$active" && "$active" != "$RELEASE" ]]; then
        ln -sfnT "$root/releases/$active" "$root/previous"
    fi
    ln -sfnT "$root/releases/$RELEASE" "$root/current"
    echo "已运行 $RELEASE"
}
update() {
    if [[ "$cmd" == update && -e "$root/paused" ]]; then echo "已暂停自动更新" >&2; return 0; fi
    RELEASE=$(python3 "$here/fetch.py" "$repo" "$active" "$root")
    [[ "$RELEASE" =~ ^[0-9a-f]{40}$ ]]
    if [[ "$active" == "$RELEASE" ]]; then echo "已是最新 $active"; return 0; fi
    deploy_release
}
# 快速发布：从标准输入读取某次提交的源码包，在本机用层缓存构建同名镜像，再走相同的迁移与切换流程。
# GitHub 之后发布的同一提交会被视为已是最新而跳过。
build() {
    RELEASE=$1
    [[ "$RELEASE" =~ ^[0-9a-f]{40}$ ]]
    if [[ "$active" == "$RELEASE" ]]; then echo "已是最新 $active"; return 0; fi
    local src
    src=$(mktemp -d)
    # 立即展开路径，函数返回后局部变量已失效。
    trap "rm -rf '$src'" EXIT
    tar -xz -C "$src"
    for service in api web; do
        docker build -q --label "org.opencontainers.image.revision=$RELEASE" \
            -f "$src/deploy/$service.Dockerfile" -t "foxhole-hub-$service:$RELEASE" "$src" >/dev/null
    done
    echo "已构建 $RELEASE"
    deploy_release
}
deploy_release() {
    local dir="$root/releases/$RELEASE/deploy"
    mkdir -p "$dir"
    for file in compose.yaml control.sh fetch.py site.caddy; do
        install -m 600 "$here/$file" "$dir/$file"
    done
    compose config --quiet
    # 绝不重建正在运行的数据库。即使只剩持久卷，也在升级表结构前先备份。
    compose up -d --no-recreate --wait --wait-timeout 120 postgres </dev/null
    backup release
    maintenance alembic upgrade head </dev/null
    maintenance python scripts/grants.py </dev/null
    if [[ "$cmd" == prepare ]]; then
        printf '%s\n' "$RELEASE" > "$root/prepared"
        return
    fi
    if [[ "$cmd" == install && "$(db psql -XAtq -U foxhole_owner -d foxhole -c 'SELECT count(*) FROM accounts')" == 0 ]]; then
        compose run --no-deps --rm maintenance python scripts/init_admin.py
    fi
    require_admin
    activate
    # 仅轮换本脚本部署且已被两个后续版本替代的镜像。
    if [[ -s "$root/older" ]]; then
        local old
        old=$(cat "$root/older")
        if [[ "$old" =~ ^[a-f0-9]{40}$ && "$old" != "$active" && "$old" != "$RELEASE" ]]; then
            for image in foxhole-hub-api foxhole-hub-web; do
                if [[ "$(docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$image:$old" 2>/dev/null || true)" == "$old" ]]; then
                    docker image rm --no-prune "$image:$old" || true
                fi
            done
        fi
    fi
    printf '%s\n' "$active" > "$root/older"
}
require_admin() {
    test "$(db psql -XAtq -U foxhole_owner -d foxhole -c "SELECT EXISTS(SELECT 1 FROM accounts WHERE role='super_admin' AND disabled_at IS NULL)" </dev/null)" = t ||
        { echo "缺少启用中的超级管理员，请执行 install 或先导入旧数据" >&2; exit 1; }
}
case "$cmd" in
    install|update|prepare) update ;;
    build) build "${2:-}" ;;
    import)
        [[ -z "$active" ]]
        RELEASE=$(cat "$root/prepared")
        shift
        maintenance python migration/legacy.py - "$@"
        ;;
    backup) backup manual ;;
    daily)
        backup daily
        find "$root/backups" -maxdepth 1 -type f -name 'daily-????????T??????Z.dump' -mtime +13 -delete
        ;;
    rollback)
        test -L "$root/previous"
        RELEASE=$(basename "$(readlink -f "$root/previous")")
        [[ "$RELEASE" =~ ^[0-9a-f]{40}$ ]]
        touch "$root/paused"
        backup rollback
        activate
        ;;
    activate) require_admin; activate ;;
    status) compose ps ;;
    *) echo "可用命令 install update build prepare import backup daily rollback activate status" >&2; exit 2 ;;
esac
