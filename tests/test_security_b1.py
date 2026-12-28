import unittest
from unittest import mock

import tools


class PowerShellAllowlistTests(unittest.TestCase):
    def test_only_approved_shapes_are_allowed(self):
        for command in ("Get-Process", "Get-Process -Id 123", "Get-Service -Name Spooler",
                        "Get-Date", "Get-Location", "Get-NetAdapter",
                        "Get-NetIPAddress -AddressFamily IPv4", "Get-NetRoute"):
            with self.subTest(command=command):
                self.assertEqual(tools._powershell_level(command), 1)

    def test_extra_parameters_and_excluded_commands_are_rejected(self):
        for command in ("Get-Command", "Get-ComputerInfo", "Get-Process -Name python",
                        "Get-Process -ComputerName remote", "Get-Service -Name *",
                        "Get-NetAdapter -CimSession remote", "Get-Date\nGet-Date"):
            with self.subTest(command=command), mock.patch.object(tools.subprocess, "run") as run:
                with self.assertRaises(tools.ToolError):
                    tools.run_powershell(command)
                run.assert_not_called()
