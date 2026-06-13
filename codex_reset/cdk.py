import csv
import io
import secrets
from datetime import datetime


def generate_cdk(prefix: str = "CDK") -> str:
    """Generate unique CDK code."""
    return f"{prefix}-{secrets.token_urlsafe(16).upper()}"


def cdk_type_from_uses(max_uses: int) -> str:
    return f"{max_uses}次"


def default_cdk_name(max_uses: int) -> str:
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    return f"{cdk_type_from_uses(max_uses)}CDK-{stamp}"


def build_cdk_csv(rows: list[dict[str, str]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["名称", "类型", "cdk"])
    for row in rows:
        writer.writerow([row["name"], row["cdk_type"], row["code"]])
    return "\ufeff" + buffer.getvalue()
