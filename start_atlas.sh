#!/bin/bash
# NextGen ATLAS AI - Linux/macOS Launcher
# Automatically sets up virtual environment, installs dependencies, initializes database, and starts the server

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$PROJECT_DIR/.venv"
PYTHON_CMD="python3"
PIP_CMD="pip"

echo -e "${BLUE}╔══════════════════════════════════════════════════════════════╗${NC}"
echo -e "${BLUE}║          NextGen ATLAS AI - Mission Control Launcher          ║${NC}"
echo -e "${BLUE}╚══════════════════════════════════════════════════════════════╝${NC}"
echo ""

# Check Python version
echo -e "${YELLOW}Checking Python version...${NC}"
if ! command -v $PYTHON_CMD &> /dev/null; then
    echo -e "${RED}Error: Python 3 not found. Please install Python 3.11 or higher.${NC}"
    exit 1
fi

PYTHON_VERSION=$($PYTHON_CMD --version | cut -d' ' -f2)
echo -e "${GREEN}Found Python $PYTHON_VERSION${NC}"

# Check Python version >= 3.11
PYTHON_MAJOR=$($PYTHON_CMD -c "import sys; print(sys.version_info.major)")
PYTHON_MINOR=$($PYTHON_CMD -c "import sys; print(sys.version_info.minor)")
if [ "$PYTHON_MAJOR" -lt 3 ] || ([ "$PYTHON_MAJOR" -eq 3 ] && [ "$PYTHON_MINOR" -lt 11 ]); then
    echo -e "${RED}Error: Python 3.11+ required. Found $PYTHON_VERSION${NC}"
    exit 1
fi

# Create virtual environment if it doesn't exist
if [ ! -d "$VENV_DIR" ]; then
    echo -e "${YELLOW}Creating virtual environment...${NC}"
    $PYTHON_CMD -m venv "$VENV_DIR"
    echo -e "${GREEN}Virtual environment created at $VENV_DIR${NC}"
else
    echo -e "${GREEN}Virtual environment already exists${NC}"
fi

# Activate virtual environment
source "$VENV_DIR/bin/activate"

# Upgrade pip
echo -e "${YELLOW}Upgrading pip...${NC}$
$PIP_CMD install --upgrade pip > /dev/null 2>&1

# Install dependencies
echo -e "${YELLOW}Installing dependencies from requirements.txt...${NC}"
if [ -f "$PROJECT_DIR/requirements.txt" ]; then
    $PIP_CMD install -r "$PROJECT_DIR/requirements.txt"
    echo -e "${GREEN}Dependencies installed${NC}"
else
    echo -e "${RED}Error: requirements.txt not found${NC}"
    exit 1
fi

# Create data directory
mkdir -p "$PROJECT_DIR/data"

# Initialize database
echo -e "${YELLOW}Initializing database...${NC}"
cd "$PROJECT_DIR"
$PYTHON_CMD -c "
from database import init_db
init_db()
print('Database initialized at ./data/atlas.db')
"
echo -e "${GREEN}Database ready${NC}"

# Check for .env file
if [ ! -f "$PROJECT_DIR/.env" ]; then
    echo -e "${YELLOW}No .env file found. Creating from template...${NC}"
    if [ -f "$PROJECT_DIR/.env.example" ]; then
        cp "$PROJECT_DIR/.env.example" "$PROJECT_DIR/.env"
        echo -e "${GREEN}Created .env from template. Please edit it to add your API keys.${NC}"
    else
        echo -e "${YELLOW}No .env.example found. Creating empty .env${NC}"
        touch "$PROJECT_DIR/.env"
    fi
fi

# Load environment variables
if [ -f "$PROJECT_DIR/.env" ]; then
    export $(grep -v '^#' "$PROJECT_DIR/.env" | xargs)
fi

# Check for API keys
if [ -z "$GEMINI_API_KEY" ] || [ -z "$TAVILY_API_KEY" ]; then
    echo -e "${YELLOW}⚠ Warning: API keys not set in .env file${NC}"
    echo -e "${YELLOW}   The app will run in Offline Safe Test Mode with sample data.${NC}"
    echo -e "${YELLOW}   Edit .env to add GEMINI_API_KEY and TAVILY_API_KEY for live research.${NC}"
    echo ""
fi

# Start the server
echo -e "${BLUE}╔══════════════════════════════════════════════════════════════╗${NC}"
echo -e "${BLUE}║  Starting NextGen ATLAS AI on http://localhost:8000          ║${NC}"
echo -e "${BLUE}║  Press Ctrl+C to stop                                        ║${NC}"
echo -e "${BLUE}╚══════════════════════════════════════════════════════════════╝${NC}"
echo ""

# Open browser (optional - uncomment if desired)
# sleep 2 && open http://localhost:8000 &

# Run the FastAPI app
cd "$PROJECT_DIR"
exec $PYTHON_CMD -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload