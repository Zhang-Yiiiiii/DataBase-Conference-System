"""创建会议系统的表和索引。"""
import argparse
import json
from pathlib import Path

import psycopg2
from psycopg2 import sql


def main() -> None:
    # 读取连接配置路径及目标 schema，依次执行建表和索引脚本
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', type=Path, required=True, help='本地连接参数 JSON')
    parser.add_argument('--schema', default='conference', help='新建的数据库 schema')
    args = parser.parse_args()
    if not args.schema or len(args.schema.encode('utf-8')) > 63 or args.schema.startswith(('pg_', 'sql_')) or args.schema in ('public','information_schema'):
        parser.error('请指定新的应用 schema 名称')
    settings = json.loads(args.config.read_text(encoding='utf-8'))
    connection = psycopg2.connect(**settings)
    try:
        # 在一个事务中创建，遇到已有 schema 或任何错误均回滚。
        with connection:
            with connection.cursor() as cursor:
                cursor.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(args.schema)))
                cursor.execute(sql.SQL('SET LOCAL search_path TO {}, pg_catalog').format(sql.Identifier(args.schema)))
                for filename in ['001_schema.sql', '002_indexes.sql']:
                    cursor.execute(Path(__file__).with_name(filename).read_text(encoding='utf-8'))
        print('Created schema:', args.schema)
    finally:
        connection.close()


if __name__ == '__main__':
    main()
