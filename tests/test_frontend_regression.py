from pathlib import Path


APP_JS = Path(__file__).parents[1] / "app" / "static" / "app.js"


def _function_source(source: str, name: str) -> str:
    start = source.index(f"function {name}(")
    opening = source.index("{", start)
    depth = 0
    for index in range(opening, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[start : index + 1]
    raise AssertionError(f"Função JavaScript incompleta: {name}")


def test_preparation_events_patch_existing_dom_instead_of_replacing_it() -> None:
    source = APP_JS.read_text(encoding="utf-8")
    queue_render = _function_source(source, "queueRender")
    incremental_update = _function_source(source, "updatePreparationView")

    assert '[data-preparation-root]' in queue_render
    assert "preparationUpdateQueued" in queue_render
    assert "updatePreparationView()" in queue_render
    assert "app.replaceChildren" not in queue_render
    assert "app.replaceChildren" not in incremental_update
    assert source.count("app.replaceChildren(") == 1


def test_preparation_metrics_have_stable_incremental_targets() -> None:
    source = APP_JS.read_text(encoding="utf-8")
    render_preparation = _function_source(source, "renderPreparation")
    render_metric = _function_source(source, "metric")
    incremental_update = _function_source(source, "updatePreparationView")

    for target in (
        "preparationRoot",
        "prepStage",
        "prepProgress",
        "prepFill",
        "prepSummary",
        "prepMetric",
    ):
        assert target in render_preparation + render_metric

    for selector in (
        "data-prep-stage",
        "data-prep-progress",
        "data-prep-fill",
        "data-prep-summary",
        "data-prep-metric",
    ):
        assert selector in incremental_update
