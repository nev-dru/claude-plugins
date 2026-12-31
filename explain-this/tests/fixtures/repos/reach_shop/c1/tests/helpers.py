import subprocess


def run(command: list[str]) -> str:
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


def refund(order) -> float:
    return order.refund()
