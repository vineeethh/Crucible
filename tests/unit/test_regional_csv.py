"""Reading CSV files saved with European settings."""

import csv
import io

import pytest

from crucible.agent import DatasetView, build_manifest
from crucible.agent.nodes import AgentContext
from crucible.domain import standard_csv
from crucible.execution import DatasetInput
from crucible.storage import ProfileFailure, profile_bytes


def rows(text: str, encoding: str = "utf-8") -> tuple[list[list[str]], str | None]:
    data, note = standard_csv(text.encode(encoding))
    return list(csv.reader(io.StringIO(data.decode("utf-8")))), note


def test_semicolons_and_decimal_commas() -> None:
    got, note = rows(
        "id;day;amount;off\n1;26.09.2024;6.244,13 €;5 %\n2;01.02.2024;251,44 €;12,5 %\n"
    )
    assert got == [
        ["id", "day", "amount", "off"],
        ["1", "26.09.2024", "6244.13 €", "5 %"],
        ["2", "01.02.2024", "251.44 €", "12.5 %"],
    ]
    assert note is not None and "'amount', 'off'" in note and "';'" in note


@pytest.mark.parametrize(
    "text",
    [
        "a,b\n1,2\n",
        'name,price\n"Smith; Jo",3\n"x",4\n',
        'a,b\n"1,5","2,5"\n',  # quoted decimals in a comma file: left alone
        "only\n1\n2\n",
        "note\nplease call; then write\nok\n",
        "a,b\n1,2,3\n4,5\n",  # broken, but no other separator fits
        "",
    ],
)
def test_other_files_are_unchanged_byte_for_byte(text: str) -> None:
    assert standard_csv(text.encode()) == (text.encode(), None)


def test_every_row_must_line_up_also_past_the_sample() -> None:
    data = ("a;b\n" + "1;2\n" * 60_000 + "1;2;3\n").encode()
    assert standard_csv(data) == (data, None)


@pytest.mark.parametrize(
    ("cells", "want"),
    [
        (["1.234.567", "12"], ["1234567", "12"]),
        (["6 244,13", "1\u202f000,5"], ["6244.13", "1000.5"]),
        (["-1,5", "n/a", "3"], ["-1.5", "n/a", "3"]),
        (["(1.200,00)", "€ 3,10"], ["(1200.00)", "€ 3.10"]),
        (["0,125", "0,250"], ["0.125", "0.250"]),
        (["1.234,5", "2.000"], ["1234.5", "2000"]),  # one clear value settles the rest
        (["12.5", "7.25"], ["12.5", "7.25"]),
        (["12.5", "7,25"], ["12.5", "7,25"]),  # two conventions: not ours to pick
        (["26.09.2024", "01.02.2024"], ["26.09.2024", "01.02.2024"]),
        (["030 123 456", "0171 22 33"], ["030 123 456", "0171 22 33"]),
        (["1.234,5 was paid, see 3,2", "no"], ["1.234,5 was paid, see 3,2", "no"]),
        (["007", "010"], ["007", "010"]),
    ],
)
def test_numbers(cells: list[str], want: list[str]) -> None:
    got, _ = rows("k;v\n" + "".join(f"x;{c}\n" for c in cells))
    assert [r[1] for r in got[1:]] == want


def test_a_number_with_two_readings_follows_its_file_or_is_reported() -> None:
    got, note = rows("price;stock\n3,50;1.200\n4,10;2.500\n")
    assert got[1:] == [["3.50", "1200"], ["4.10", "2500"]]
    assert note is not None and "two ways" not in note
    got, note = rows("name;stock\na;1.200\nb;2.500\n")
    assert got[1:] == [["a", "1.200"], ["b", "2.500"]]
    assert note is not None and "'stock' can be read two ways" in note


def test_tabs_quotes_and_windows_encoding() -> None:
    got, _ = rows('a\tb\n"x\ty"\t1,5\n', "cp1252")
    assert got == [["a", "b"], ["x\ty", "1.5"]]
    got, _ = rows("stadt;preis\nKöln;2,50 €\n", "cp1252")
    assert got == [["stadt", "preis"], ["Köln", "2.50 €"]]
    got, _ = rows("a\tb\n1\t2\n", "utf-16")
    assert got == [["a", "b"], ["1", "2"]]


def test_upload_profile_manifest_and_program_agree() -> None:
    data = b"id;price\n1;2,50\n2;1.000,25\n"
    upload = profile_bytes(data, content_type="text/csv")
    assert not isinstance(upload, ProfileFailure)
    assert [(c.name, c.dtype) for c in upload.columns] == [("id", "Int64"), ("price", "Float64")]
    [manifest] = build_manifest([DatasetInput("s.csv", "text/csv", "", data)])
    assert [c.dtype for c in manifest.columns] == ["Int64", "Float64"]
    ctx = AgentContext(
        persistence=None,  # type: ignore[arg-type]
        model=None,  # type: ignore[arg-type]
        executor=None,  # type: ignore[arg-type]
        limits=None,  # type: ignore[arg-type]
        dataset=DatasetView(
            version_id="v",
            object_key="o",
            content_sha256="abc",
            media_type="text/csv",
            filename="s.csv",
            profile=[],
            row_count=2,
        ),
        dataset_bytes=data,
        extra_files=(DatasetInput("t.csv", "text/csv", "def", b"a;b\n1;2\n"),),
    )
    assert [f.content for f in ctx.files] == [b"id,price\n1,2.50\n2,1000.25\n", b"a,b\n1,2\n"]
    assert [f.sha256 for f in ctx.files] == ["abc", "def"]  # still the uploaded file
    assert len(ctx.file_notes) == 2 and "s.csv" in ctx.file_notes[0]
