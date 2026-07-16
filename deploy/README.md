# DBBridge Production Deployment

Deploy DBBridge library + optional SaaS to production or VM.

## Quick Start

### Option 1: Library Only (CLI)

```bash
bash deploy.sh
dbbridge --version
dbbridge scan --from sqlite --to postgres ./src
```

### Option 2: Full Stack (Library + SaaS + Databases)

```bash
bash deploy.sh --saas
docker-compose up -d
# API: http://localhost:8001
# Frontend: http://localhost:5173
```

---

## Prerequisites

- **Linux/macOS** (Ubuntu 20.04+ or equivalent)
- **Docker & Docker Compose** (for full stack)
- **Python 3.9+** (for library only)
- **pip** (Python package manager)
- **Git**
- **curl** (for health checks)

### Install Prerequisites

```bash
# Ubuntu/Debian
sudo apt-get update
sudo apt-get install -y python3 python3-pip git docker.io docker-compose

# Start Docker
sudo systemctl start docker
sudo usermod -aG docker $USER
```

---

## Deployment Options

### Option A: Library Only (Minimal)

**Size:** ~500MB  
**Services:** 1 (CLI)  
**Databases:** None (you bring your own)

```bash
# 1. Run setup
bash deploy.sh

# 2. Install library
dbbridge --version

# 3. Use CLI
dbbridge scan --from sqlite --to postgres ./src
dbbridge plan --from sqlite --to postgres schema.sql
dbbridge auto --from sqlite --to postgres --apply
```

**Cost:** Free (CLI only, no services)

---

### Option B: Full Stack (Production)

**Size:** ~4GB (with databases)  
**Services:** 9 (API, Frontend, PostgreSQL, MongoDB, Neo4j, Cassandra, Redis, Nginx, Monitoring)  
**Databases:** All included

```bash
# 1. Configure
cp .env.example .env.production
nano .env.production  # Edit configuration

# 2. Setup infrastructure
bash deploy.sh --saas

# 3. Start services
docker-compose -f docker-compose.yml up -d

# 4. Verify
curl http://localhost:8001/health
open http://localhost:5173  # Frontend

# 5. Check status
docker-compose ps
```

**Cost:** Depends on infrastructure (EC2, VPS, bare metal)

---

## Installation Methods

### Method 1: Direct Shell Script (Simple)

```bash
curl -fsSL https://raw.githubusercontent.com/tvost2/dbbridgekit/main/deploy/deploy.sh | bash
```

### Method 2: Manual Steps (Detailed)

```bash
# Clone repository
git clone https://github.com/tvost2/dbbridgekit.git
cd dbbridgekit/deploy

# Run setup
bash deploy.sh --saas --port 8000 --env production

# Start services
docker-compose up -d
```

### Method 3: Ansible/Terraform (Enterprise)

See `infrastructure/` directory for IaC templates.

---

## Configuration

### Environment Variables

Edit `.env.production` before starting:

```bash
# Critical
ENVIRONMENT=production
CLAUDE_API_KEY=sk-...  # For AI suggestions

# Database
DB_PASS=your-secure-password
NEO4J_PASSWORD=your-secure-password

# Security
SECRET_KEY=your-secret-key-64-chars

# Email
SMTP_PASSWORD=your-email-app-password
```

### Configuration File

Edit `/opt/dbbridge/config/dbbridge.yml`:

```yaml
library:
  install_dir: /opt/dbbridge/lib/dbbridgekit

saas:
  enabled: true
  api_port: 8001
  frontend_port: 5173
  
backup:
  enabled: true
  schedule: "0 2 * * *"  # Daily 2 AM
```

---

## Usage

### CLI (Library Only)

```bash
# Analyze project
dbbridge scan --from sqlite --to postgres ./src

# Translate schema
dbbridge translate --from sqlite --to mongodb schema.sql

# Plan migration
dbbridge plan --from sqlite --to postgres schema.sql --output plan.json

# Full migration
dbbridge auto --from sqlite --to postgres --apply --confirm-production

# Eject (remove DBBridge from code)
dbbridge eject --from sqlite --to postgres ./src --apply
```

### Web UI (Full Stack)

1. Open http://localhost:5173
2. Sign up / Login
3. Create migration project
4. Select source/target databases
5. Run migration
6. View reports

### API (Programmatic)

```bash
# Get available databases
curl http://localhost:8001/api/databases

# Create migration job
curl -X POST http://localhost:8001/api/migrations \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "source": "sqlite:mydb.db",
    "target": "postgres://...",
    "auto_execute": false
  }'

# Check job status
curl http://localhost:8001/api/migrations/job-123 \
  -H "Authorization: Bearer $TOKEN"
```

---

## Management

### Start Services

```bash
# Start all
docker-compose up -d

# Start specific service
docker-compose up -d dbbridge-api

# View logs
docker-compose logs -f dbbridge-api
```

### Stop Services

```bash
docker-compose down
```

### View Status

```bash
# All services
docker-compose ps

# Specific service
docker-compose logs dbbridge-api --tail 100

# Health check
curl http://localhost:8001/health
```

### Update

```bash
cd /opt/dbbridge/lib/dbbridgekit
git pull origin main
pip install -e ".[server]"

cd /opt/dbbridge/saas/dbbridgekit-saas
git pull origin main
docker-compose build --no-cache
docker-compose up -d
```

### Backup

```bash
# Manual backup
docker-compose exec postgres pg_dump -U dbbridge dbbridge | gzip > backup-$(date +%Y%m%d).sql.gz

# Automated (daily, see .env.production)
ls -la /opt/dbbridge/backups/
```

### Rollback

```bash
# Restore from backup
docker-compose exec postgres psql -U dbbridge dbbridge < backup-20260716.sql

# Restart services
docker-compose restart dbbridge-api
```

---

## Monitoring

### Prometheus (Metrics)

```bash
# Access metrics
open http://localhost:9090

# Query examples
- dbbridge_migrations_total
- dbbridge_migration_duration_seconds
- dbbridge_rows_migrated_total
```

### Grafana (Dashboards)

```bash
# Access dashboards
open http://localhost:3000
# Login: admin / admin
```

### Logs

```bash
# View real-time logs
docker-compose logs -f

# API logs
tail -f /opt/dbbridge/logs/api.log

# Migration logs
tail -f /opt/dbbridge/logs/migration.log
```

---

## Troubleshooting

### Port Already in Use

```bash
# Check what's using port 8001
lsof -i :8001

# Use different port
docker-compose -e API_PORT=8002 up -d
```

### Database Connection Failed

```bash
# Test PostgreSQL connection
docker-compose exec postgres psql -U dbbridge -d dbbridge

# Test MongoDB connection
docker-compose exec mongodb mongosh

# Check logs
docker-compose logs postgres
```

### Out of Memory

```bash
# Increase Docker memory
docker update --memory 4g dbbridge-api

# Check usage
docker stats
```

### API Not Starting

```bash
# Check logs
docker-compose logs dbbridge-api

# Common issues:
# - SECRET_KEY not set
# - Database not ready
# - Port already in use

# Restart
docker-compose restart dbbridge-api
```

---

## Security

### Firewall

```bash
# Allow only necessary ports
sudo ufw allow 80/tcp     # HTTP
sudo ufw allow 443/tcp    # HTTPS
sudo ufw deny 8001/tcp    # Block API from outside (use Nginx)
```

### HTTPS/SSL

```bash
# Generate self-signed cert
openssl req -x509 -newkey rsa:4096 -nodes -out cert.pem -keyout key.pem -days 365

# Or use Let's Encrypt
certbot certonly --standalone -d your-domain.com

# Configure Nginx (see nginx.conf)
```

### Secrets Management

```bash
# Never commit .env files
echo ".env.production" >> .gitignore

# Use secret management tool
export CLAUDE_API_KEY=$(aws secretsmanager get-secret-value --secret-id claude-api-key)
```

---

## Performance Tuning

### Database Optimization

```bash
# PostgreSQL indexes (auto-created on startup)
docker-compose exec postgres psql -U dbbridge -c "CREATE INDEX ON migrations(status);"

# MongoDB sharding (if needed)
# Neo4j memory (edit docker-compose.yml)
NEO4J_dbms_memory_heap_maxSize=2G
```

### API Optimization

```bash
# Increase workers
API_WORKERS=8

# Connection pooling (auto)
# Caching (Redis, auto)
```

---

## Backup & Disaster Recovery

### Automated Backups

```bash
# Enabled by default (see .env.production)
BACKUP_ENABLED=true
BACKUP_SCHEDULE=0 2 * * *  # Daily 2 AM

# Backups stored in
ls /opt/dbbridge/backups/
```

### Manual Backup

```bash
docker-compose exec postgres pg_dump -U dbbridge dbbridge | gzip > /opt/dbbridge/backups/manual-backup.sql.gz
```

### Recovery

```bash
# Stop services
docker-compose down

# Restore database
docker-compose up -d postgres
sleep 10
gunzip -c /opt/dbbridge/backups/backup-20260716.sql.gz | docker-compose exec -T postgres psql -U dbbridge

# Start remaining services
docker-compose up -d
```

---

## Scaling

### Horizontal (Multiple Servers)

```bash
# Use load balancer (Nginx, ALB)
# Deploy API on server1, server2, server3
# All connect to shared PostgreSQL
```

### Vertical (More Resources)

```bash
# Increase container limits
docker update --cpus 4 --memory 8g dbbridge-api

# Increase database resources
docker update --cpus 4 --memory 16g dbbridge-postgres
```

---

## Support & Issues

- **Documentation:** https://github.com/tvost2/dbbridgekit#docs
- **Issues:** https://github.com/tvost2/dbbridgekit/issues
- **Discussions:** https://github.com/tvost2/dbbridgekit/discussions
- **Email:** support@dbbridge.dev (when SaaS launches)

---

## License

- **Library (main):** MIT (free, open source)
- **SaaS:** Proprietary (commercial licensing TBD)

---

**Ready to deploy? Run:** `bash deploy.sh --saas`
