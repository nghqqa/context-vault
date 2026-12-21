# -*- coding: utf-8 -*-
"""生成任务分配计划 scenarios/plan.json (固定 32 个虚构仓库 × 5 任务 = 160 任务)。

每个仓库拿 5 个互不相同的场景; 场景在全部 160 个槽位上均匀出现 (每类 10 个)。
困难标签: 5 类场景自带"天然标签" (结构上必须成立), 另外两类标签 (tool_log_buried /
vocabulary_mismatch) 轮转指派到可承载的任务上, 保证 7 类标签各 ≥ 10 个任务。
一次性脚本, 产物入库; 调整仓库 / 配额时重跑。
"""
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent

REPOS = [
    ("harbor-ledger-service", "en", "billing ledger for a fintech API", ["Go 1.22", "PostgreSQL 15", "Redis", "gRPC"]),
    ("xingtu-message-gateway", "zh", "物联网设备消息接入网关", ["Java 17", "Netty", "Kafka", "Protobuf"]),
    ("ferry-shipment-tracker", "en", "parcel shipment tracking with geofencing", ["TypeScript", "Node 20", "PostGIS", "React"]),
    ("spruce-config-center", "zh", "微服务配置中心", ["Java 17", "Spring Boot", "MySQL 8", "Nacos 协议"]),
    ("beacon-mobile-analytics", "en", "mobile app event ingestion and dashboards", ["Kotlin", "ClickHouse", "Kafka", "Python"]),
    ("lattice-ml-feature-store", "en", "ML feature store serving online features", ["Python 3.11", "Redis", "Parquet", "FastAPI"]),
    ("qingwu-survey-platform", "zh", "在线问卷投放与回收平台", ["Python 3.11", "Django", "PostgreSQL", "Celery"]),
    ("drift-s3-backup-tool", "en", "CLI tool backing up directories to S3-compatible storage", ["Rust", "Tokio", "SQLite"]),
    ("ember-video-transcoder", "en", "video transcoding pipeline for a course platform", ["Python 3.11", "FFmpeg", "Celery", "Redis"]),
    ("vermilion-risk-engine", "zh", "支付交易实时风控规则引擎", ["Go 1.22", "Redis", "gRPC", "Protobuf"]),
    ("oakley-docs-site-generator", "en", "static documentation site generator", ["Python 3.11", "Jinja2", "Markdown"]),
    ("cedar-firmware-ota", "en", "OTA firmware update server for embedded devices", ["C++20", "MQTT", "SQLite", "Python"]),
    ("egret-commerce-search", "zh", "电商商品搜索与排序服务", ["Java 17", "Elasticsearch 8", "Redis", "Spring Boot"]),
    ("copper-robot-scheduler", "en", "warehouse robot task scheduler", ["Python 3.11", "PostgreSQL", "asyncio", "ROS 2"]),
    ("tidepool-weather-ingest", "en", "weather station data ingestion and ETL", ["Python 3.11", "pandas", "PostgreSQL", "cron"]),
    ("dangan-emr-service", "zh", "医院电子病历读写服务", ["C# .NET 8", "SQL Server", "HL7 FHIR", "Redis"]),
    ("kestrel-log-agent", "en", "log shipping agent for Kubernetes nodes", ["Go 1.22", "Filebeat", "Kafka", "systemd"]),
    ("switchyard-identity-broker", "en", "SSO identity broker for internal apps", ["Python 3.11", "FastAPI", "OIDC", "PostgreSQL"]),
    ("xuanwu-archive-backup", "zh", "数据库归档与备份工具", ["Python 3.11", "MySQL 8", "minio", "APScheduler"]),
    ("mallard-price-poller", "en", "flight and hotel price polling service", ["Python 3.11", "httpx", "PostgreSQL", "Redis"]),
    ("granary-graphql-bff", "en", "GraphQL backend-for-frontend for a retail app", ["TypeScript", "Node 20", "GraphQL", "Redis"]),
    ("zichen-content-moderation", "zh", "UGC 内容审核服务", ["Python 3.11", "FastAPI", "Redis", "ONNX Runtime"]),
    ("halcyon-image-portfolio", "en", "photographer portfolio and print ordering web app", ["Ruby 3.2", "Rails 7", "PostgreSQL", "Sidekiq"]),
    ("aqueduct-ci-runner", "en", "self-hosted CI job runner", ["Go 1.22", "Docker API", "gRPC", "SQLite"]),
    ("weian-notes-app", "zh", "跨端笔记同步应用", ["TypeScript", "React Native", "Node 20", "SQLite"]),
    ("skylark-email-delivery", "en", "transactional email delivery service", ["Python 3.11", "SMTP", "PostgreSQL", "Celery"]),
    ("bastion-secrets-broker", "en", "secrets broker with lease and audit", ["Go 1.22", "SQLite", "gRPC", "Vault API"]),
    ("maidong-alert-platform", "zh", "监控告警与值班平台", ["Go 1.22", "Prometheus", "Alertmanager", "React"]),
    ("dunlin-tile-server", "en", "map tile server for a cycling app", ["Go 1.22", "Protobuf", "S3", "PostGIS"]),
    ("rivulet-data-quality", "en", "data quality check framework for warehouses", ["Python 3.11", "SQL", "DuckDB", "YAML"]),
    ("lighthouse-ticketing", "zh", "客服工单系统", ["Python 3.11", "Django", "MySQL 8", "Redis"]),
    ("onyx-matchmaker", "en", "online game matchmaking service", ["Go 1.22", "Redis", "NATS", "gRPC"]),
]

SCENARIOS = (
    "bug_fix", "feature_impl", "stack_trace_root_cause", "api_compat_change",
    "dependency_upgrade", "sqlite_migration", "concurrency_lock", "cache_invalidation",
    "file_path_encoding", "unit_test_regression", "cross_session_experience", "superseded_plan",
    "falsified_solution", "same_name_different_module", "similar_error_different_root_cause",
    "no_relevant_history",
)
NATURAL_TAG = {
    "stack_trace_root_cause": "solution_in_later_message",
    "cross_session_experience": "multi_session_evidence",
    "same_name_different_module": "same_name_different_module",
    "superseded_plan": "stale_stronger_keyword_match",
    "falsified_solution": "multiple_candidates_one_verified",
}
FEATURE_SCENARIOS = {"feature_impl", "api_compat_change", "dependency_upgrade", "sqlite_migration",
                     "no_relevant_history"}
DIFFICULTIES = ("easy", "medium", "hard")


def main():
    assert len(REPOS) == 32 and len({r[0] for r in REPOS}) == 32
    repos = []
    for r, (rid, lang, domain, stack) in enumerate(REPOS):
        scenarios = [SCENARIOS[(5 * r + j) % 16] for j in range(5)]
        assert len(set(scenarios)) == 5
        extra = "tool_log_buried" if r % 2 == 0 else "vocabulary_mismatch"
        tasks = []
        for j, scn in enumerate(scenarios):
            tags = [NATURAL_TAG[scn]] if scn in NATURAL_TAG else []
            tasks.append({"scenario": scn,
                          "task_type": "feature" if scn in FEATURE_SCENARIOS else "bug_fix",
                          "difficulty": DIFFICULTIES[(r + j) % 3],
                          "required_tags": tags})
        # 轮转指派额外标签: no_relevant_history 无金标不能承载; vocabulary_mismatch 不与"同名不同模块"叠加
        for k in range(5):
            t = tasks[(r + k) % 5]
            if t["scenario"] == "no_relevant_history":
                continue
            if extra == "vocabulary_mismatch" and t["scenario"] == "same_name_different_module":
                continue
            if extra not in t["required_tags"]:
                t["required_tags"].append(extra)
            break
        repos.append({"repo_id": rid, "language": lang, "domain": domain, "stack": stack, "tasks": tasks})
    tag_counts, scn_counts, type_counts = {}, {}, {}
    for repo in repos:
        for t in repo["tasks"]:
            scn_counts[t["scenario"]] = scn_counts.get(t["scenario"], 0) + 1
            type_counts[t["task_type"]] = type_counts.get(t["task_type"], 0) + 1
            for tag in t["required_tags"]:
                tag_counts[tag] = tag_counts.get(tag, 0) + 1
    langs = {}
    for repo in repos:
        langs[repo["language"]] = langs.get(repo["language"], 0) + 5
    plan = {"version": 1, "tasks_total": sum(len(r["tasks"]) for r in repos),
            "by_scenario": scn_counts, "by_task_type": type_counts, "by_tag_required": tag_counts,
            "tasks_by_language": langs, "repos": repos}
    out = HERE / "scenarios" / "plan.json"
    out.write_text(json.dumps(plan, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: plan[k] for k in ("tasks_total", "by_scenario", "by_task_type", "by_tag_required",
                                            "tasks_by_language")}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
