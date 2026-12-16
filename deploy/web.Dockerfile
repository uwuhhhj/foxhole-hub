FROM caddy:2.11.3@sha256:ec18ee54aab3315c22e25f3b2babda73ff8007d39b13b3bd1bfffa2f0444c7d9
# 静态站只监听 8080。清除上游二进制的低端口权限，兼容 cap_drop: ALL。
RUN setcap -r /usr/bin/caddy
COPY LICENSE /usr/share/doc/foxhole-hub/LICENSE
COPY apps/inventory/ /srv/
# 游戏静态数据与图标，网页按 /game/ 读取。
COPY packages/game-data/ /srv/game/
USER 10001:10001
CMD ["caddy","file-server","--root","/srv","--listen",":8080"]
