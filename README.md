# Python Environment Setup

Follow these steps to create and activate a virtual environment and install dependencies.

## 1. Create a Virtual Environment

```bash
python -m venv .venv
```

## 2. Activate the Virtual Environment (Windows)

```powershell
.venv\Scripts\activate
```

## 3. Upgrade pip

```bash
python.exe -m pip install --upgrade pip
```

## 4. Install Project Dependencies

```bash
pip install -r requirements.txt
```

## 5. Create the Kernel (Optional)

```bash
ipython kernel install --user --name=.venv
```