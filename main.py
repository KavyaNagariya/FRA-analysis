from pathlib import Path
from src.data_loader import load_fra_data
from src.analyzer import advanced_analysis

PROJECT_ROOT = Path(__file__).resolve().parent

healthy = load_fra_data(PROJECT_ROOT / "data" / "fra_healthy.csv")
faulty = load_fra_data(PROJECT_ROOT / "data" / "fra_faulty.csv")

result = advanced_analysis(healthy, faulty)

print(result)