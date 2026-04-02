import os
import json
import stat
import shutil
import subprocess
from dotenv import load_dotenv
from fastmcp import FastMCP
from git import Repo

load_dotenv()

WORKSPACE_PATH = r"C:\AGENTICAI\agentic-ai-poc"
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")

mcp = FastMCP("pipeline-mcp-server")

def force_remove(func, path, exc):
    os.chmod(path, stat.S_IWRITE)
    func(path)

@mcp.tool()
def clone_repo_func(owner: str, repo_name: str) -> str:
    """Clone a GitHub repository to local workspace."""
    try:
        token = GITHUB_TOKEN
        repo_url = "https://" + owner + ":" + token + "@github.com/" + owner + "/" + repo_name + ".git"
        dest_dir = os.path.join(WORKSPACE_PATH, repo_name)

        if os.path.exists(dest_dir):
            shutil.rmtree(dest_dir, onerror=force_remove)

        os.makedirs(dest_dir, exist_ok=True)
        Repo.clone_from(repo_url, dest_dir)
        return "Repository cloned successfully to " + dest_dir
    except Exception as e:
        print("REAL ERROR:", str(e))
        return "Failed to clone repo: " + str(e)

@mcp.tool()
def run_flake8_func(repo_name: str) -> str:
    """Run flake8 linting on the repository."""
    try:
        repo_path = os.path.join(WORKSPACE_PATH, repo_name)
        if not os.path.exists(repo_path):
            return "Repository path not found"

        report_txt  = os.path.join(repo_path, "flake8_report.txt")
        report_json = os.path.join(repo_path, "flake8_report.json")

        result = subprocess.run(
            ["flake8", repo_path, "--exclude=.git,__pycache__,venv", "--max-line-length=120"],
            capture_output=True,
            text=True
        )

        with open(report_txt, "w", encoding="utf-8") as f:
            f.write(result.stdout if result.stdout.strip() else "No linting issues found.\n")

        issues = []
        for line in result.stdout.splitlines():
            try:
                file_and_pos, message = line.rsplit(":", 1)
                file_path, line_no, col_no = file_and_pos.rsplit(":", 2)
                issues.append({
                    "file": file_path.strip(),
                    "line": int(line_no.strip()),
                    "column": int(col_no.strip()),
                    "message": message.strip()
                })
            except Exception:
                continue

        with open(report_json, "w", encoding="utf-8") as f:
            json.dump({
                "repository": repo_name,
                "total_issues": len(issues),
                "issues": issues
            }, f, indent=4, ensure_ascii=False)

        if result.stdout.strip() == "":
            return "Lint completed. No issues found."
        return "Lint completed. Issues found: " + str(len(issues))
    except Exception as e:
        return "Lint failed: " + str(e)

@mcp.tool()
def run_pytest_func(repo_name: str) -> str:
    """Run pytest on the repository."""
    try:
        repo_path = os.path.join(WORKSPACE_PATH, repo_name)
        if not os.path.exists(repo_path):
            return "Repository path not found: " + repo_path

        report_txt  = os.path.join(repo_path, "test_report.txt")
        report_json = os.path.join(repo_path, "test_report.json")

        with open(report_txt, "w", encoding="utf-8") as f:
            result = subprocess.run(
                ["pytest", repo_path, "--json-report", "--json-report-file=" + report_json],
                stdout=f,
                stderr=subprocess.STDOUT,
                text=True
            )

        if os.path.exists(report_json):
            with open(report_json, "r", encoding="utf-8") as f:
                data = json.load(f)
            with open(report_json, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4, ensure_ascii=False)

            summary = data.get("summary", {})
            return ("Tests completed. Total: " + str(summary.get("total", 0)) +
                    " Passed: " + str(summary.get("passed", 0)) +
                    " Failed: " + str(summary.get("failed", 0)) +
                    " Errors: " + str(summary.get("errors", 0)))

        if "failed" in open(report_txt).read().lower():
            return "Tests failed"
        return "Tests passed"
    except Exception as e:
        return "Tests failed: " + str(e)

if __name__ == "__main__":
    mcp.run(transport="http", host="localhost", port=8001)
