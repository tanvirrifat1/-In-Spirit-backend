# VPS Deployment Guide

This guide covers deploying the backend to an Ubuntu/Debian VPS using Docker Compose, PostgreSQL 16, Redis, and Daphne.

---

## 1. Prerequisites on the VPS
Connect to your VPS via SSH and install Docker and Docker Compose plugin:

```bash
# Update packages
sudo apt update && sudo apt upgrade -y

# Install Docker
curl -fsSL https://get.docker.com -o get-docker.sh
sudo sh get-docker.sh

# Add current user to docker group
sudo usermod -aG docker $USER
newgrp docker

# Verify installation
docker --version
docker compose version
```

---

## 2. Clone the Repository & Configure Environment

```bash
# Clone the repository
git clone <your-git-repo-url> /opt/backend
cd /opt/backend

# Create production .env from the template
cp .env.example .env
nano .env
```

### Essential `.env` settings to change for production:
1. **`DEBUG`**: Set to `False`.
2. **`SECRET_KEY`**: Generate a strong secret key using:
   ```bash
   python3 -c "import secrets; print(secrets.token_urlsafe(50))"
   ```
3. **`ALLOWED_HOSTS`**: Set to your domain and VPS IP (e.g., `api.yourdomain.com,123.45.67.89`).
4. **`CSRF_TRUSTED_ORIGINS`**: Include your HTTPS domain (e.g., `https://api.yourdomain.com`).
5. **`POSTGRES_PASSWORD`**: Use a strong random password for the PostgreSQL database.
6. **`DJANGO_SUPERUSER_*`**: Set your desired initial admin email and password.
7. **`STRIPE_*`**: Set your production Stripe keys and webhook secrets.
8. **`FIREBASE_CREDENTIALS`**: Place your Firebase service account JSON key in `secrets/` and reference it.

---

## 3. Build & Run Containers

```bash
docker compose up -d --build
```

To view logs and verify that migrations ran successfully:
```bash
docker compose logs -f server
```

The database migrations (`python manage.py migrate`), static files collection (`collectstatic`), and admin account setup will execute automatically inside the `server` container on boot.

---

## 4. Reverse Proxy & SSL (Domain Setup)

Since WebSockets (`wss://`) and Stripe webhooks require SSL (HTTPS), set up Nginx and Certbot on the VPS host:

### Install Nginx & Certbot
```bash
sudo apt install -y nginx certbot python3-certbot-nginx
```

### Configure Nginx Site (`/etc/nginx/sites-available/backend`)
```nginx
server {
    server_name api.yourdomain.com;

    client_max_body_size 100M;

    location / {
        proxy_pass http://127.0.0.1:7001;

        # WebSocket support
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";

        # Headers
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        proxy_read_timeout 86400s;
        proxy_send_timeout 86400s;
    }
}
```

### Enable Site and Obtain Free SSL Certificate
```bash
sudo ln -s /etc/nginx/sites-available/backend /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl reload nginx

# Obtain SSL with Let's Encrypt
sudo certbot --nginx -d api.yourdomain.com
```

---

## 5. Maintenance Commands

- **Restart services**: `docker compose restart`
- **Rebuild after git pull**: `docker compose up -d --build`
- **View logs**: `docker compose logs -f`
- **Run Django commands manually**:
  ```bash
  docker compose exec server python manage.py <command>
  ```
- **Access PostgreSQL CLI**:
  ```bash
  docker compose exec db psql -U postgres -d inspirit_db
  ```
