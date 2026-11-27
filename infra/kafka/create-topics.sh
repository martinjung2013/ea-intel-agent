#!/bin/sh
# 토픽 생성 (멱등). 파티션 키 = job_id / alert_id / document_id
set -e
B=kafka:9092
K=/opt/kafka/bin/kafka-topics.sh
for spec in "ea.crawl.requested:6:604800000" "ea.crawl.completed:3:2592000000" \
            "ea.document.analyzed:6:604800000" "ea.alert.created:3:2592000000" "ea.crawl.dlq:1:2592000000" \
            "ea.rag.indexed:3:604800000" "ea.rag.improve.requested:1:2592000000" \
            "ea.official.sync.requested:1:2592000000"; do
  name=$(echo "$spec" | cut -d: -f1); parts=$(echo "$spec" | cut -d: -f2); ret=$(echo "$spec" | cut -d: -f3)
  $K --bootstrap-server $B --create --if-not-exists --topic "$name" --partitions "$parts" \
     --replication-factor 1 --config retention.ms="$ret"
done
$K --bootstrap-server $B --list
