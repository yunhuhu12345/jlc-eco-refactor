"""命令入口的 Windows GBK 输出回归测试。"""

import io
import sys
import unittest
from unittest.mock import patch

from jlc_eco_refactor import cli


class TestCliEncoding(unittest.TestCase):
    def test_gbk_console_streams_accept_unicode_after_main(self) -> None:
        text = "¥20 / 0→0 / ±5%"
        out, err = (
            io.TextIOWrapper(io.BytesIO(), encoding="gbk", errors="strict", write_through=True)
            for _ in range(2)
        )
        with out, err, patch.object(sys, "stdout", out), patch.object(sys, "stderr", err):
            def doctor(config):
                print(text)
                print(text, file=sys.stderr)
                return 0

            with patch.object(cli, "load_dotenv_file"), patch.object(cli, "run_doctor", side_effect=doctor):
                self.assertEqual(cli.main(["doctor"]), 0)

            for stream in (out, err):
                self.assertEqual(stream.encoding, "utf-8")
                self.assertEqual(stream.errors, "replace")
                self.assertIn(text, stream.buffer.getvalue().decode("utf-8"))
