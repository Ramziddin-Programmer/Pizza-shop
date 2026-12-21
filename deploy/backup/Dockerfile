# Zaxira xizmati: pg_dump (PostgreSQL 16) + age (shifrlash) + rclone (Backblaze B2) + curl (Telegram)
FROM postgres:16-alpine
RUN apk add --no-cache age rclone curl
COPY backup.sh /usr/local/bin/pizzashop-backup
RUN sed -i 's/\r$//' /usr/local/bin/pizzashop-backup && chmod 755 /usr/local/bin/pizzashop-backup
ENTRYPOINT ["pizzashop-backup"]
CMD ["loop"]
