"""Java LanguageAnalyzer tests."""

from pathlib import Path

import pytest

from app.core.enums import LanguageSupportStatus, UsageKind
from app.scanners.analyzers import get_analyzer, list_analyzers
from app.scanners.analyzers.base import LanguageAnalyzer
from app.scanners.analyzers.java import JavaAnalyzer
from app.scanners.pipelines import get_pipeline, list_language_support
from app.scanners.pipelines.java import JavaPipeline


FIXTURE_ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "java_sample_repo"


@pytest.fixture
def sample_repo() -> Path:
    assert FIXTURE_ROOT.exists()
    return FIXTURE_ROOT


def test_registry_and_pipeline_resolve_java(sample_repo: Path) -> None:
    analyzer = get_analyzer("java")
    assert isinstance(analyzer, JavaAnalyzer)
    assert isinstance(analyzer, LanguageAnalyzer)
    assert analyzer.language_id == "java"
    assert analyzer.ecosystem == "Maven"

    detection = analyzer.detect(sample_repo)
    assert detection.language_id == "java"
    assert {"maven", "gradle"}.issubset(set(detection.package_managers))
    assert detection.classification.support_status == (
        LanguageSupportStatus.SUPPORTED.value
    )
    assert isinstance(get_pipeline(detection.classification), JavaPipeline)

    analyzers = {row["language_id"]: row for row in list_analyzers()}
    support = {row["language_id"]: row for row in list_language_support()}
    assert analyzers["java"]["status"] == "implemented"
    assert analyzers["java"]["ecosystem"] == "Maven"
    assert support["java"]["support_status"] == "supported"


def test_parse_pom_and_basic_gradle_dependencies(sample_repo: Path) -> None:
    result = JavaAnalyzer().parse_dependencies(sample_repo)
    merged = {dependency.normalized_name: dependency for dependency in result.merged_by_name()}

    assert result.files_found == ["build.gradle", "build.gradle.kts", "pom.xml"]
    assert merged["com.google.guava:guava"].version == "33.2.1-jre"
    assert merged["com.google.guava:guava"].is_direct is True
    assert merged["org.apache.commons:commons-lang3"].version == "3.14.0"
    assert merged["org.apache.commons:commons-lang3"].is_dev is True
    assert merged["org.slf4j:slf4j-api"].version == "2.0.13"
    assert merged["org.junit.jupiter:junit-jupiter"].version == "5.10.2"
    assert all(dependency.ecosystem == "Maven" for dependency in merged.values())


def test_java_import_analysis_reads_java_files_only(sample_repo: Path) -> None:
    result = JavaAnalyzer().analyze_api_usage(sample_repo)

    assert result.files_parsed == 1
    assert {usage.package_name for usage in result.usages} == {
        "com.google.guava:guava",
        "org.apache.commons:commons-lang3",
        "org.slf4j:slf4j-api",
    }
    assert all(usage.usage_kind == UsageKind.IMPORT.value for usage in result.usages)
    assert all(
        usage.context["limitation"] == "imports_only_no_java_ast_or_api_calls"
        for usage in result.usages
    )
    assert "org.junit.jupiter:junit-jupiter" not in {
        usage.package_name for usage in result.usages
    }


def test_dependency_graph_uses_pom_dependencies_and_management(sample_repo: Path) -> None:
    graph = JavaAnalyzer().build_dependency_graph(sample_repo)
    nodes = {node.normalized_name: node for node in graph.nodes}
    edges = {
        (edge.from_package, edge.to_package, edge.relationship) for edge in graph.edges
    }

    assert "com.verspect:java-sample" in nodes
    assert (
        "com.verspect:java-sample",
        "com.google.guava:guava",
        "depends_on",
    ) in edges
    assert (
        "com.verspect:java-sample",
        "com.google.guava:guava",
        "manages",
    ) in edges
    assert "org.slf4j:slf4j-api" in graph.used_packages


def test_pom_license_evidence_is_coordinate_specific(sample_repo: Path) -> None:
    licenses = JavaAnalyzer().pom_licenses(sample_repo)

    assert licenses["com.verspect:java-sample"] == "Apache-2.0"
    assert licenses["org.apache.commons:commons-lang3"] == "Apache-2.0"
    assert "com.google.guava:guava" not in licenses


def test_gradle_parser_ignores_nonliteral_and_multiline_declarations() -> None:
    dependencies = JavaAnalyzer._parse_gradle(
        """
        implementation("com.example:literal:1.2.3")
        implementation("com.example:variable:$version")
        implementation(
            "com.example:multiline:2.0.0"
        )
        """
    )

    assert [dependency.package_name for dependency in dependencies] == [
        "com.example:literal",
    ]


def test_parse_version_catalog_resolves_inline_and_ref_versions() -> None:
    toml_content = """
    [versions]
    core = "1.12.0"
    junit = "5.10.2"

    [libraries]
    androidx-core = { module = "androidx.core:core-ktx", version.ref = "core" }
    groovy-core = { group = "org.codehaus.groovy", name = "groovy", version = "3.0.5" }
    shorthand = "com.example:shorthand:2.0.0"
    unresolved-ref = { module = "com.example:unresolved", version.ref = "missing" }
    complex-version = { module = "com.example:complex", version = { strictly = "1.0" } }
    no-version = { module = "com.example:no-version" }
    """
    catalog = JavaAnalyzer._parse_version_catalog(toml_content)

    assert catalog["androidx.core"] == ("androidx.core:core-ktx", "1.12.0")
    assert catalog["androidx-core"] == ("androidx.core:core-ktx", "1.12.0")
    assert catalog["groovy.core"] == ("org.codehaus.groovy:groovy", "3.0.5")
    assert catalog["groovyCore"] == ("org.codehaus.groovy:groovy", "3.0.5")
    assert catalog["shorthand"] == ("com.example:shorthand", "2.0.0")
    assert catalog["unresolved.ref"] == ("com.example:unresolved", None)
    assert catalog["complex.version"] == ("com.example:complex", None)
    assert catalog["no.version"] == ("com.example:no-version", None)


def test_parse_gradle_resolves_catalog_aliases_and_supported_configurations() -> None:
    catalog = {
        "androidx.core": ("androidx.core:core-ktx", "1.12.0"),
        "retrofit": ("com.squareup.retrofit2:retrofit", "2.9.0"),
        "junit.jupiter": ("org.junit.jupiter:junit-jupiter", "5.10.2"),
        "lombok": ("org.projectlombok:lombok", "1.18.30"),
        "unresolved.ver": ("com.example:unresolved-ver", None),
    }

    gradle_text = """
    implementation(libs.androidx.core)
    api libs.retrofit
    testImplementation(libs.junit.jupiter)
    compileOnly(libs.lombok)
    implementation(libs.unresolved.ver)
    implementation(libs.missing.lib)
    implementation(libs.foo.bar.get())
    implementation("com.google.guava:guava:33.2.1-jre")
    """

    dependencies = JavaAnalyzer._parse_gradle(gradle_text, catalog=catalog)
    by_name = {dep.normalized_name: dep for dep in dependencies}

    assert "androidx.core:core-ktx" in by_name
    assert by_name["androidx.core:core-ktx"].version == "1.12.0"
    assert by_name["androidx.core:core-ktx"].constraint == "==1.12.0"
    assert by_name["androidx.core:core-ktx"].is_direct is True
    assert by_name["androidx.core:core-ktx"].is_dev is False
    assert by_name["androidx.core:core-ktx"].marker == "gradle_configuration=implementation"

    assert "com.squareup.retrofit2:retrofit" in by_name
    assert by_name["com.squareup.retrofit2:retrofit"].version == "2.9.0"
    assert by_name["com.squareup.retrofit2:retrofit"].is_dev is False
    assert by_name["com.squareup.retrofit2:retrofit"].marker == "gradle_configuration=api"

    assert "org.junit.jupiter:junit-jupiter" in by_name
    assert by_name["org.junit.jupiter:junit-jupiter"].version == "5.10.2"
    assert by_name["org.junit.jupiter:junit-jupiter"].is_dev is True
    assert by_name["org.junit.jupiter:junit-jupiter"].marker == "gradle_configuration=testImplementation"

    assert "org.projectlombok:lombok" in by_name
    assert by_name["org.projectlombok:lombok"].is_dev is False
    assert by_name["org.projectlombok:lombok"].marker == "gradle_configuration=compileOnly"

    assert "com.example:unresolved-ver" in by_name
    assert by_name["com.example:unresolved-ver"].version is None
    assert by_name["com.example:unresolved-ver"].constraint is None

    # Literal dependency parsed alongside catalog aliases
    assert "com.google.guava:guava" in by_name
    assert by_name["com.google.guava:guava"].version == "33.2.1-jre"

    # Unresolved/complex references are not emitted
    assert len(dependencies) == 6


def test_parse_dependencies_with_gradle_version_catalog(tmp_path: Path) -> None:
    gradle_dir = tmp_path / "gradle"
    gradle_dir.mkdir(parents=True, exist_ok=True)
    catalog_file = gradle_dir / "libs.versions.toml"
    catalog_file.write_text(
        """
        [versions]
        core = "1.12.0"
        junit = "5.10.2"

        [libraries]
        androidx-core = { module = "androidx.core:core-ktx", version.ref = "core" }
        junit-jupiter = { module = "org.junit.jupiter:junit-jupiter", version.ref = "junit" }
        guava = { module = "com.google.guava:guava", version = "33.2.1-jre" }
        unresolved = { module = "com.example:unresolved", version.ref = "nonexistent" }
        """,
        encoding="utf-8",
    )

    build_gradle = tmp_path / "build.gradle.kts"
    build_gradle.write_text(
        """
        dependencies {
            implementation(libs.androidx.core)
            testImplementation(libs.junit.jupiter)
            implementation(libs.guava)
            implementation(libs.unresolved)
            implementation(libs.unknown.library)
            implementation("org.apache.commons:commons-lang3:3.14.0")
        }
        """,
        encoding="utf-8",
    )

    analyzer = JavaAnalyzer()
    result = analyzer.parse_dependencies(tmp_path)
    merged = {dep.normalized_name: dep for dep in result.merged_by_name()}

    assert any(f.endswith("libs.versions.toml") for f in result.files_found)
    assert any(f.endswith("build.gradle.kts") for f in result.files_found)

    assert merged["androidx.core:core-ktx"].version == "1.12.0"
    assert merged["androidx.core:core-ktx"].is_direct is True
    assert merged["androidx.core:core-ktx"].is_dev is False

    assert merged["org.junit.jupiter:junit-jupiter"].version == "5.10.2"
    assert merged["org.junit.jupiter:junit-jupiter"].is_dev is True

    assert merged["com.google.guava:guava"].version == "33.2.1-jre"
    assert merged["org.apache.commons:commons-lang3"].version == "3.14.0"

    assert merged["com.example:unresolved"].version is None
    assert merged["com.example:unresolved"].constraint is None

    assert "unknown.library" not in merged
