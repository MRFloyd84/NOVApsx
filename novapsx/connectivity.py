# SPDX-License-Identifier: GPL-3.0-only
"""Bounded console requests; credentials travel on stdin, never in argv/config."""
import json
import subprocess

COUNTRIES = ('DE', 'AT', 'CH', 'NL', 'BE', 'FR', 'GB', 'IE', 'ES', 'IT', 'PT',
             'DK', 'SE', 'NO', 'FI', 'PL', 'CZ', 'US', 'CA', 'AU', 'NZ', 'JP')


class ConnectivityManager:
    def request(self, action, **values):
        try:
            result = subprocess.run(
                ['sudo', '-n', '/usr/local/sbin/novapsx-connectivity', action],
                input=json.dumps(values), text=True, capture_output=True, timeout=100,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError('Systemeinrichtung nicht erreichbar.') from exc
        if result.returncode:
            # Never forward subprocess output that could contain a secret.
            try:
                message = json.loads(result.stdout)['error']
            except (ValueError, KeyError, TypeError):
                message = 'Systemeinrichtung fehlgeschlagen.'
            raise RuntimeError(message)
        try:
            return json.loads(result.stdout)
        except ValueError as exc:
            raise RuntimeError('Ungültige Systemantwort.') from exc
