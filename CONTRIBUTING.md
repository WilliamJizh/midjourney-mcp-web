# Contributing

Contributions are welcome.

Before opening a pull request:

1. Run tests:

   ```bash
   uv run --extra dev pytest
   ```

2. Build the package:

   ```bash
   uv run --extra dev python -m build
   ```

3. Scan for secrets:

   ```bash
   git grep -n -I -E 'TOKEN_R=|TOKEN_I=|AuthUserTokenV3_[ri]=[^"[:space:]]+|gho_|sk-[A-Za-z0-9]|BEGIN (RSA|OPENSSH|PRIVATE) KEY'
   ```

Never include real Midjourney cookie values in test fixtures, docs, logs, or screenshots.

