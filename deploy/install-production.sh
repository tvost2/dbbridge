#!/bin/bash
# DBBridge Production Auto-Install
# Run this on your VM: bash install-production.sh
# Usage: bash install-production.sh --domain dbbridge.mytheria.com.br --email admin@mytheria.com.br

set -e

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo -e "${GREEN}"
echo "╔════════════════════════════════════════════════════════╗"
echo "║  DBBridge Production Auto-Install                      ║"
echo "║  (Run on VM, installs everything automatically)        ║"
echo "╚════════════════════════════════════════════════════════╝"
echo -e "${NC}"

# Parse arguments
DOMAIN=""
EMAIL=""
SAAS=true
ENVIRONMENT="production"

while [[ $# -gt 0 ]]; do
    case $1 in
        --domain) DOMAIN="$2"; shift 2 ;;
        --email) EMAIL="$2"; shift 2 ;;
        --no-saas) SAAS=false; shift ;;
        --env) ENVIRONMENT="$2"; shift 2 ;;
        *) echo "Unknown: $1"; exit 1 ;;
    esac
done

if [ -z "$DOMAIN" ]; then
    echo -e "${YELLOW}Interactive mode - enter details:${NC}"
    read -p "Domain (ex: dbbridge.mytheria.com.br): " DOMAIN
    read -p "Admin email (ex: admin@mytheria.com.br): " EMAIL
    read -p "Install SaaS? (y/n, default y): " SAAS_INPUT
    [ "$SAAS_INPUT" = "n" ] && SAAS=false
fi

if [ -z "$EMAIL" ]; then
    EMAIL="admin@${DOMAIN}"
fi

echo ""
echo -e "${GREEN}Configuration:${NC}"
echo "  Domain: $DOMAIN"
echo "  Email: $EMAIL"
echo "  SaaS: $SAAS"
echo "  Environment: $ENVIRONMENT"
echo ""

# Step 1: System updates
echo -e "${YELLOW}[1/10]${NC} Updating system..."
sudo apt-get update -qq
sudo apt-get upgrade -y -qq

# Step 2: Install dependencies
echo -e "${YELLOW}[2/10]${NC} Installing dependencies..."
sudo apt-get install -y -qq \
    curl wget git htop tmux \
    python3.9 python3-pip \
    docker.io docker-compose \
    nginx certbot python3-certbot-nginx \
    postgresql postgresql-contrib \
    build-essential libssl-dev libffi-dev \
    lsof ufw

# Step 3: Configure firewall
echo -e "${YELLOW}[3/10]${NC} Configuring firewall..."
sudo ufw --force enable
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow 22/tcp     # SSH
sudo ufw allow 80/tcp     # HTTP
sudo ufw allow 443/tcp    # HTTPS
sudo ufw allow 5432/tcp   # PostgreSQL (internal only, restrict later)

# Step 4: Start Docker
echo -e "${YELLOW}[4/10]${NC} Starting Docker..."
sudo systemctl start docker
sudo systemctl enable docker
sudo usermod -aG docker $USER
newgrp docker <<EOFNEWGRP
echo "Docker group updated"
EOFNEWGRP

# Step 5: Create installation directory
echo -e "${YELLOW}[5/10]${NC} Creating installation directory..."
INSTALL_DIR="/opt/dbbridge"
sudo mkdir -p "$INSTALL_DIR"/{lib,saas,data,logs,backups,config,ssl}
sudo chown -R $USER:$USER "$INSTALL_DIR"

# Step 6: Clone DBBridge library
echo -e "${YELLOW}[6/10]${NC} Cloning DBBridge library..."
cd "$INSTALL_DIR/lib"
if [ ! -d "dbbridgekit" ]; then
    git clone https://github.com/tvost2/dbbridgekit.git
fi
cd dbbridgekit
git pull origin main
pip3 install -e ".[server]" -q

# Step 7: Configure environment
echo -e "${YELLOW}[7/10]${NC} Configuring environment..."
cat > "$INSTALL_DIR/.env.production" <<EOF
ENVIRONMENT=production
DEBUG=false
INSTALL_DIR=$INSTALL_DIR
DOMAIN=$DOMAIN
EMAIL=$EMAIL

API_PORT=8001
API_HOST=0.0.0.0
FRONTEND_PORT=5173

DB_USER=dbbridge
DB_PASS=$(openssl rand -base64 32)
DB_HOST=postgres
DB_PORT=5432
DB_NAME=dbbridge

MONGODB_URI=mongodb://mongodb:27017/dbbridge
NEO4J_URI=bolt://neo4j:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=$(openssl rand -base64 16)
CASSANDRA_HOSTS=cassandra:9042

REDIS_URL=redis://redis:6379/0

SECRET_KEY=$(openssl rand -base64 64)
JWT_EXPIRATION=86400

LOG_LEVEL=INFO
LOG_DIR=$INSTALL_DIR/logs

BACKUP_ENABLED=true
BACKUP_SCHEDULE="0 2 * * *"
BACKUP_DIR=$INSTALL_DIR/backups
BACKUP_RETENTION_DAYS=30

RATE_LIMIT_ENABLED=true
RATE_LIMIT_REQUESTS=1000
ALLOWED_ORIGINS=https://$DOMAIN,http://localhost:5173
EOF

chmod 600 "$INSTALL_DIR/.env.production"
echo "✓ Environment configured"

# Step 8: Copy deployment files
echo -e "${YELLOW}[8/10]${NC} Setting up deployment files..."
cp "$INSTALL_DIR/lib/dbbridgekit/deploy/docker-compose.yml" "$INSTALL_DIR/"
cd "$INSTALL_DIR"

# Step 9: Configure Nginx
echo -e "${YELLOW}[9/10]${NC} Configuring Nginx..."
sudo tee /etc/nginx/sites-available/dbbridge > /dev/null <<EOF
upstream dbbridge_api {
    server localhost:8001;
}

upstream dbbridge_frontend {
    server localhost:5173;
}

server {
    listen 80;
    server_name $DOMAIN www.$DOMAIN;

    # Redirect HTTP to HTTPS
    return 301 https://\$server_name\$request_uri;
}

server {
    listen 443 ssl http2;
    server_name $DOMAIN www.$DOMAIN;

    # SSL certificates (from Let's Encrypt)
    ssl_certificate /etc/letsencrypt/live/$DOMAIN/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/$DOMAIN/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers HIGH:!aNULL:!MD5;

    # Security headers
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Frame-Options "SAMEORIGIN" always;

    # Gzip compression
    gzip on;
    gzip_types text/plain text/css application/json application/javascript;

    # API proxy
    location /api/ {
        proxy_pass http://dbbridge_api;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;

        # WebSocket support
        proxy_http_version 1.1;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection "upgrade";
    }

    # Frontend
    location / {
        proxy_pass http://dbbridge_frontend;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }

    # Static files caching
    location ~* \.(js|css|png|jpg|jpeg|gif|ico)$ {
        expires 30d;
        add_header Cache-Control "public, immutable";
    }
}
EOF

# Enable Nginx site
sudo ln -sf /etc/nginx/sites-available/dbbridge /etc/nginx/sites-enabled/
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t

# Step 10: Get SSL certificate
echo -e "${YELLOW}[10/10]${NC} Setting up SSL certificate..."
if sudo certbot certonly --standalone -d "$DOMAIN" -d "www.$DOMAIN" \
    --non-interactive --agree-tos -m "$EMAIL" 2>/dev/null; then
    echo -e "${GREEN}✓ SSL certificate obtained${NC}"
else
    echo -e "${YELLOW}⚠ SSL certificate setup - manual intervention needed${NC}"
    echo "Run: sudo certbot certonly --standalone -d $DOMAIN -d www.$DOMAIN -m $EMAIL"
fi

# Start services
echo ""
echo -e "${GREEN}Starting services...${NC}"
sudo systemctl restart nginx
cd "$INSTALL_DIR"
docker-compose up -d

# Wait for services
echo "Waiting for services to start..."
sleep 10

# Verify
echo ""
echo -e "${GREEN}═══════════════════════════════════════════════════════${NC}"
echo -e "${GREEN}✓ Installation Complete!${NC}"
echo -e "${GREEN}═══════════════════════════════════════════════════════${NC}"
echo ""
echo "🌐 Access your DBBridge installation:"
echo "   URL: https://$DOMAIN"
echo "   API: https://$DOMAIN/api"
echo ""
echo "📊 System Info:"
echo "   Install Dir: $INSTALL_DIR"
echo "   Docker: $(docker --version)"
echo "   Nginx: $(nginx -v 2>&1 | cut -d' ' -f3)"
echo ""
echo "📝 Important Files:"
echo "   Config: $INSTALL_DIR/.env.production"
echo "   Logs: $INSTALL_DIR/logs/"
echo "   Data: $INSTALL_DIR/data/"
echo "   Backups: $INSTALL_DIR/backups/"
echo ""
echo "🔧 Useful Commands:"
echo "   Status: docker-compose -f $INSTALL_DIR/docker-compose.yml ps"
echo "   Logs: docker-compose -f $INSTALL_DIR/docker-compose.yml logs -f"
echo "   Stop: docker-compose -f $INSTALL_DIR/docker-compose.yml down"
echo "   Restart: docker-compose -f $INSTALL_DIR/docker-compose.yml restart"
echo ""
echo "✅ Next steps:"
echo "   1. Navigate to https://$DOMAIN"
echo "   2. Create an account"
echo "   3. Start your first migration"
echo ""
echo "📞 Support:"
echo "   GitHub: https://github.com/tvost2/dbbridgekit"
echo "   Docs: https://github.com/tvost2/dbbridgekit#docs"
echo ""
