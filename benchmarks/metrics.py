"""Objective benchmark metrics for CADGEN AI (extraction & geometry kept strictly separate)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class ExtractionMetrics:
    total_cases: int = 0
    template_matches: int = 0
    parameter_exact_cases: int = 0
    unit_conversion_total: int = 0
    unit_conversion_passed: int = 0
    missing_gate_total: int = 0
    missing_gate_passed: int = 0
    invalid_gate_total: int = 0
    invalid_gate_passed: int = 0

    @property
    def template_accuracy(self) -> float:
        return round(100.0 * self.template_matches / max(1, self.total_cases), 2)

    @property
    def parameter_accuracy(self) -> float:
        complete_cases = self.total_cases - self.missing_gate_total
        return round(100.0 * self.parameter_exact_cases / max(1, complete_cases), 2)

    @property
    def unit_conversion_accuracy(self) -> float:
        return round(100.0 * self.unit_conversion_passed / max(1, self.unit_conversion_total), 2)

    @property
    def missing_detection_accuracy(self) -> float:
        return round(100.0 * self.missing_gate_passed / max(1, self.missing_gate_total), 2)


@dataclass
class GeometryMetrics:
    total_valid_targets: int = 0
    brep_valid_count: int = 0
    bbox_within_tol_count: int = 0
    volume_within_tol_count: int = 0
    export_consistent_count: int = 0
    end_to_end_passed_count: int = 0
    bbox_errors_mm: List[float] = field(default_factory=list)
    volume_rel_errors_pct: List[float] = field(default_factory=list)
    hole_position_errors_mm: List[float] = field(default_factory=list)

    @property
    def brep_validity_rate(self) -> float:
        return round(100.0 * self.brep_valid_count / max(1, self.total_valid_targets), 2)

    @property
    def bbox_pass_rate(self) -> float:
        return round(100.0 * self.bbox_within_tol_count / max(1, self.total_valid_targets), 2)

    @property
    def volume_pass_rate(self) -> float:
        return round(100.0 * self.volume_within_tol_count / max(1, self.total_valid_targets), 2)

    @property
    def export_consistency_rate(self) -> float:
        return round(100.0 * self.export_consistent_count / max(1, self.total_valid_targets), 2)

    @property
    def end_to_end_success_rate(self) -> float:
        return round(100.0 * self.end_to_end_passed_count / max(1, self.total_valid_targets), 2)

    @property
    def mean_bbox_error_mm(self) -> float:
        return round(sum(self.bbox_errors_mm) / max(1, len(self.bbox_errors_mm)), 5)

    @property
    def max_bbox_error_mm(self) -> float:
        return round(max(self.bbox_errors_mm, default=0.0), 5)

    @property
    def mean_volume_rel_error_pct(self) -> float:
        return round(sum(self.volume_rel_errors_pct) / max(1, len(self.volume_rel_errors_pct)), 5)

    @property
    def max_volume_rel_error_pct(self) -> float:
        return round(max(self.volume_rel_errors_pct, default=0.0), 5)

    @property
    def mean_hole_position_error_mm(self) -> float:
        return round(sum(self.hole_position_errors_mm) / max(1, len(self.hole_position_errors_mm)), 5)


@dataclass
class BenchmarkSummary:
    parser_mode: str
    model_version: str
    extraction: ExtractionMetrics
    geometry: GeometryMetrics
    per_template: Dict[str, Dict[str, Any]]
    failures: List[Dict[str, Any]]
