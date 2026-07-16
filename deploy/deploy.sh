#!/bin/bash
# DBBridge Production Deploy Script
# Usage: ./deploy.sh [--saas] [--port 8000] [--env production]

set -e

echo "🚀 DBBridge Production Deploy"
echo "========================================"

# Parse arguments
DEPLOY_SAAS=false
SAAS_PORT=8000
API_PORT=8001
FRONTEND_PORT=5173
ENVIRONMENT="production"
INSTALL_DIR="/opt/dbbridge"

while [[ $# -gt 0 ]]; do
    case $1 in
        --saas) DEPLOY_SAAS=true; shift ;;
        --port) SAAS_PORT="$2"; shift 2 ;;
        --env) ENVIRONMENT="$2"; shift 2 ;;
        --dir) INSTALL_DIR="$2"; shift 2 ;;
        *) echo "Unknown option: $1"; exit 1 ;;
    esac
done

echo "Install directory: $INSTALL_DIR"
echo "Environment: $ENVIRONMENT"
echo "Deploy SaaS: $DEPLOY_SAAS"

# 1. Create directory structure
echo ""
echo "1️⃣ Creating directory structure..."
sudo mkdir -p "$INSTALL_DIR"/{lib,saas,data,logs,backups}
sudo chown -R "$USER:$USER" "$INSTALL_DIR"

# 2. Clone/update library
echo ""
echo "2️⃣ Installing DBBridge library..."
if [ -d "$INSTALL_DIR/lib/dbbridgekit" ]; then
    cd "$INSTALL_DIR/lib/dbbridgekit"
    git pull origin main
else
    cd "$INSTALL_DIR/lib"
    git clone https://github.com/tvost2/dbbridgekit.git
    cd dbbridgekit
fi

# Install library
pip install -e ".[server]" --quiet

# 3. Clone/update SaaS (if requested)
if [ "$DEPLOY_SAAS" = true ]; then
    echo ""
    echo "3️⃣ Installing DBBridge SaaS..."
    if [ -d "$INSTALL_DIR/saas/dbbridgekit-saas" ]; then
        cd "$INSTALL_DIR/saas/dbbridgekit-saas"
        git pull origin main
    else
        cd "$INSTALL_DIR/saas"
        git clone https://github.com/tvost2/dbbridgekit-saas.git
        cd dbbridgekit-saas
    fi

    # Install SaaS dependencies
    pip install -r requirements.txt --quiet
    npm install --quiet 2>/dev/null || true

    # Setup environment
    if [ ! -f ".env.production" ]; then
        echo "Creating .env.production from .env.example..."
        cp .env.example .env.production
        sed -i "s|INSTALL_DIR|$INSTALL_DIR|g" .env.production
        sed -i "s|PORT_SAAS|$SAAS_PORT|g" .env.production
        sed -i "s|PORT_API|$API_PORT|g" .env.production
        sed -i "s|ENVIRONMENT|$ENVIRONMENT|g" .env.production
    fi

    # Create systemd services
    echo "Creating systemd services..."
    sudo tee /etc/systemd/system/dbbridge-api.service > /dev/null <<EOF
[Unit]
Description=DBBridge API Server
After=network.target

[Service]
Type=simple
User=$USER
WorkingDirectory=$INSTALL_DIR/saas/dbbridgekit-saas
Environment="PATH=/home/$USER/.local/bin:/usr/local/bin:/usr/bin"
EnvironmentFile=$INSTALL_DIR/saas/dbbridgekit-saas/.env.production
ExecStart=/usr/bin/python -m uvicorn dbbridge.server.app:app --host 0.0.0.0 --port $API_PORT
Restart=always
RestartSec=10
StandardOutput=append:$INSTALL_DIR/logs/api.log
StandardError=append:$INSTALL_DIR/logs/api-error.log

[Install]
WantedBy=multi-user.target
EOF

    sudo tee /etc/systemd/system/dbbridge-frontend.service > /dev/null <<EOF
[Unit]
Description=DBBridge Frontend
After=network.target

[Service]
Type=simple
User=$USER
WorkingDirectory=$INSTALL_DIR/saas/dbbridgekit-saas/dbbridge/app
ExecStart=/usr/bin/npm run preview -- --host 0.0.0.0 --port $FRONTEND_PORT
Restart=always
RestartSec=10
StandardOutput=append:$INSTALL_DIR/logs/frontend.log
StandardError=append:$INSTALL_DIR/logs/frontend-error.log

[Install]
WantedBy=multi-user.target
EOF

    sudo systemctl daemon-reload
fi

# 4. Setup library CLI
echo ""
echo "4️⃣ Setting up DBBridge CLI..."
sudo tee /usr/local/bin/dbbridge > /dev/null <<'EOF'
#!/bin/bash
cd /opt/dbbridge/lib/dbbridgekit
python -m dbbridge.cli "$@"
EOF
sudo chmod +x /usr/local/bin/dbbridge

# 5. Create config
echo ""
echo "5️⃣ Creating configuration..."
mkdir -p "$INSTALL_DIR/config"
cat > "$INSTALL_DIR/config/dbbridge.yml" <<EOF
# DBBridge Configuration

library:
  install_dir: $INSTALL_DIR/lib/dbbridgekit
  cache_dir: $INSTALL_DIR/data/cache
  log_dir: $INSTALL_DIR/logs

databases:
  # Connection strings for testing/automation
  sqlite: sqlite:///$INSTALL_DIR/data/test.db
  postgres: postgresql://user:pass@localhost/dbbridge
  mongodb: mongodb://localhost:27017/dbbridge
  neo4j: bolt://localhost:7687

saas:
  enabled: $DEPLOY_SAAS
  api_port: $API_PORT
  frontend_port: $FRONTEND_PORT
  api_url: http://localhost:$API_PORT
  frontend_url: http://localhost:$FRONTEND_PORT
  environment: $ENVIRONMENT

backup:
  enabled: true
  dir: $INSTALL_DIR/backups
  schedule: "0 2 * * *"  # Daily at 2 AM

logging:
  level: INFO
  format: json
  dir: $INSTALL_DIR/logs
EOF

# 6. Setup logging
echo ""
echo "6️⃣ Setting up logging..."
mkdir -p "$INSTALL_DIR/logs"
touch "$INSTALL_DIR/logs"/{api,frontend,migration,validation}.log
chmod 755 "$INSTALL_DIR/logs"

# 7. Create helper scripts
echo ""
echo "7️⃣ Creating helper scripts..."

cat > "$INSTALL_DIR/start.sh" <<'EOF'
#!/bin/bash
echo "Starting DBBridge services..."
if [ "$1" = "--saas" ] || systemctl is-enabled dbbridge-api &>/dev/null; then
    sudo systemctl start dbbridge-api dbbridge-frontend
    echo "✓ SaaS services started"
else
    echo "✓ Library ready (use 'dbbridge' command)"
fi
EOF
chmod +x "$INSTALL_DIR/start.sh"

cat > "$INSTALL_DIR/stop.sh" <<'EOF'
#!/bin/bash
echo "Stopping DBBridge services..."
sudo systemctl stop dbbridge-api dbbridge-frontend 2>/dev/null || true
echo "✓ Services stopped"
EOF
chmod +x "$INSTALL_DIR/stop.sh"

cat > "$INSTALL_DIR/status.sh" <<'EOF'
#!/bin/bash
echo "DBBridge Status"
echo "==============="
echo ""
echo "Library:"
dbbridge --version 2>/dev/null || echo "  Not installed"
echo ""
if systemctl is-enabled dbbridge-api &>/dev/null; then
    echo "SaaS:"
    echo "  API: $(systemctl is-active dbbridge-api)"
    echo "  Frontend: $(systemctl is-active dbbridge-frontend)"
    echo ""
    echo "URLs:"
    echo "  API: http://localhost:8001"
    echo "  Frontend: http://localhost:5173"
else
    echo "SaaS: Not installed"
fi
EOF
chmod +x "$INSTALL_DIR/status.sh"

# 8. Final setup
echo ""
echo "8️⃣ Final setup..."
cat > "$INSTALL_DIR/README.md" <<EOF
# DBBridge Production Setup

Install location: $INSTALL_DIR

## Quick Start

### Library Only (CLI)
\`\`\`bash
dbbridge scan --from sqlite --to postgres ./src
dbbridge plan --from sqlite --to postgres schema.sql
dbbridge auto --from sqlite --to postgres --apply
\`\`\`

### With SaaS
\`\`\`bash
$INSTALL_DIR/start.sh --saas
# API: http://localhost:8001
# Frontend: http://localhost:5173
\`\`\`

### Management
\`\`\`bash
$INSTALL_DIR/status.sh          # Check services
$INSTALL_DIR/start.sh            # Start services
$INSTALL_DIR/stop.sh             # Stop services
\`\`\`

## Logs
- API: $INSTALL_DIR/logs/api.log
- Frontend: $INSTALL_DIR/logs/frontend.log
- Migrations: $INSTALL_DIR/logs/migration.log

## Configuration
Edit: $INSTALL_DIR/config/dbbridge.yml

## Updates
\`\`\`bash
cd $INSTALL_DIR/lib/dbbridgekit && git pull
cd $INSTALL_DIR/saas/dbbridgekit-saas && git pull
$INSTALL_DIR/start.sh --saas
\`\`\`
EOF

# 9. Summary
echo ""
echo "========================================"
echo "✅ Installation Complete!"
echo "========================================"
echo ""
echo "Install directory: $INSTALL_DIR"
echo "Configuration: $INSTALL_DIR/config/dbbridge.yml"
echo ""
echo "📚 CLI Usage:"
echo "  dbbridge --help"
echo "  dbbridge scan --from sqlite --to postgres ./src"
echo ""
if [ "$DEPLOY_SAAS" = true ]; then
    echo "🌐 SaaS Services:"
    echo "  Start: $INSTALL_DIR/start.sh --saas"
    echo "  Status: $INSTALL_DIR/status.sh"
    echo "  API: http://localhost:$API_PORT"
    echo "  Frontend: http://localhost:$FRONTEND_PORT"
else
    echo "💡 To install SaaS later:"
    echo "  $0 --saas"
fi
echo ""
echo "📖 Documentation: $INSTALL_DIR/README.md"
echo ""
