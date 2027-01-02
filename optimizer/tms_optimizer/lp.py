"""A thin modelling layer over HiGHS, the open-source LP/MILP solver.

Rows and columns are added one at a time with plain dictionaries, then handed
to HiGHS in one call. Minimisation is assumed throughout.
"""
from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass, field

import highspy
import numpy as np

INF = highspy.kHighsInf
# A running count for this process, for finding out where time goes: how many models were solved, the seconds that
# took, and how many were cut off by their time limit rather than finishing.
STATS = {"solves": 0, "seconds": 0.0, "at_time_limit": 0, "longest": 0.0}


@dataclass
class Result:
    status: str  # optimal | feasible | infeasible | unbounded | error
    objective: float = math.nan
    x: list[float] = field(default_factory=list)
    row_dual: list[float] = field(default_factory=list)
    col_dual: list[float] = field(default_factory=list)
    gap: float = 0.0
    bound: float = math.nan
    seconds: float = 0.0
    nodes: int = 0

    @property
    def ok(self) -> bool:
        return self.status in ("optimal", "feasible")


class Model:
    def __init__(self) -> None:
        self.cost: list[float] = []
        self.lb: list[float] = []
        self.ub: list[float] = []
        self.integer: list[bool] = []
        self.names: list[str] = []
        self.rows: list[tuple[float, float, dict[int, float]]] = []
        self.row_names: list[str] = []

    def var(self, cost: float = 0.0, lb: float = 0.0, ub: float = INF, integer: bool = False, name: str = "") -> int:
        self.cost.append(float(cost))
        self.lb.append(float(lb))
        self.ub.append(float(ub))
        self.integer.append(integer)
        self.names.append(name)
        return len(self.cost) - 1

    def row(self, coefs: dict[int, float], lb: float = -INF, ub: float = INF, name: str = "") -> int:
        self.rows.append((float(lb), float(ub), {k: float(v) for k, v in coefs.items() if v != 0.0}))
        self.row_names.append(name)
        return len(self.rows) - 1

    @property
    def n_vars(self) -> int:
        return len(self.cost)

    @property
    def n_rows(self) -> int:
        return len(self.rows)

    def solve(self, time_limit: float = 20.0, mip_gap: float = 1e-4, relax: bool = False, threads: int = 2) -> Result:
        t0 = time.time()
        if not self.cost:
            return Result("optimal", 0.0)
        h = highspy.Highs()
        h.setOptionValue("output_flag", False)
        h.setOptionValue("time_limit", float(time_limit))
        h.setOptionValue("mip_rel_gap", float(mip_gap))
        # TMS_SOLVER_THREADS overrides how many processor threads HiGHS may use for one model
        h.setOptionValue("threads", int(os.environ.get("TMS_SOLVER_THREADS") or threads))
        lp = highspy.HighsLp()
        lp.num_col_ = self.n_vars
        lp.num_row_ = self.n_rows
        lp.col_cost_ = np.array(self.cost, dtype=np.double)
        lp.col_lower_ = np.array(self.lb, dtype=np.double)
        lp.col_upper_ = np.array(self.ub, dtype=np.double)
        lp.row_lower_ = np.array([r[0] for r in self.rows], dtype=np.double)
        lp.row_upper_ = np.array([r[1] for r in self.rows], dtype=np.double)
        start, index, value = [0], [], []
        for _, _, coefs in self.rows:
            index.extend(coefs.keys())
            value.extend(coefs.values())
            start.append(len(index))
        lp.a_matrix_.format_ = highspy.MatrixFormat.kRowwise
        lp.a_matrix_.start_ = np.array(start, dtype=np.int32)
        lp.a_matrix_.index_ = np.array(index, dtype=np.int32)
        lp.a_matrix_.value_ = np.array(value, dtype=np.double)
        is_mip = (not relax) and any(self.integer)
        if is_mip:
            lp.integrality_ = [highspy.HighsVarType.kInteger if i else highspy.HighsVarType.kContinuous for i in self.integer]
        h.passModel(lp)
        h.run()
        ms = h.getModelStatus()
        info = h.getInfo()
        sol = h.getSolution()
        S = highspy.HighsModelStatus
        has_sol = info.primal_solution_status == 2  # feasible point
        if ms == S.kOptimal:
            status = "optimal"
        elif ms in (S.kInfeasible, S.kUnboundedOrInfeasible) and not has_sol:
            status = "infeasible"
        elif ms == S.kUnbounded:
            status = "unbounded"
        elif has_sol:
            status = "feasible"
        else:
            status = "infeasible" if ms == S.kInfeasible else "error"
        res = Result(status, seconds=time.time() - t0)
        STATS["solves"] += 1
        STATS["seconds"] += res.seconds
        STATS["longest"] = max(STATS["longest"], res.seconds)
        STATS["at_time_limit"] += int(ms == S.kTimeLimit)
        if res.ok:
            res.objective = info.objective_function_value
            res.x = list(sol.col_value)
            if is_mip:
                res.gap = float(info.mip_gap) if math.isfinite(info.mip_gap) else 0.0
                res.bound = float(info.mip_dual_bound)
                res.nodes = int(info.mip_node_count)
            else:
                res.row_dual = list(sol.row_dual)
                res.col_dual = list(sol.col_dual)
                res.bound = res.objective
        return res
