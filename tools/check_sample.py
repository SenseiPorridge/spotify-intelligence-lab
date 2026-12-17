import duckdb, sys
d = sys.argv[1]
con = duckdb.connect()
con.execute(f"""create table plays as select * from read_json('{d}/Streaming_History_Audio_*.json',
  format='array', columns={{ts:'TIMESTAMPTZ', ms_played:'BIGINT', master_metadata_track_name:'VARCHAR',
  master_metadata_album_artist_name:'VARCHAR', master_metadata_album_album_name:'VARCHAR', spotify_track_uri:'VARCHAR',
  episode_show_name:'VARCHAR', reason_end:'VARCHAR', skipped:'BOOLEAN', conn_country:'VARCHAR', shuffle:'BOOLEAN'}})""")
q = lambda s: print(con.sql(s))
con.execute("SET TimeZone='Europe/London'")
q("select count(*) AS plays, round(sum(ms_played)/3.6e6) AS hours, min(ts), max(ts), count(distinct master_metadata_album_artist_name) AS artists, count(distinct spotify_track_uri) AS tracks from plays")
q("select year(ts) AS y, round(sum(ms_played)/3.6e6) AS hours, round(sum(ms_played)/3.6e6/count(distinct ts::date),2) AS h_per_active_day from plays group by 1 order by 1")
q("select master_metadata_album_artist_name AS artist, round(sum(ms_played)/3.6e6,1) AS hours, count(*) AS plays from plays where spotify_track_uri is not null group by 1 order by 2 desc limit 6")
# six bands monthly, 48 complete months Nov 2022 - Oct 2026
q("""with top6 as (select master_metadata_album_artist_name AS a from plays where spotify_track_uri is not null group by 1 order by sum(ms_played) desc limit 6)
select a, count(*) filter (where h>0) AS months_with_listening, round(max(h),1) AS best_month_h, round(sum(h),1) AS total_h from (
 select master_metadata_album_artist_name AS a, date_trunc('month', ts) AS m, sum(ms_played)/3.6e6 AS h from plays
 where master_metadata_album_artist_name in (select a from top6) and ts >= '2022-11-01' and ts < '2026-11-01' group by 1,2) group by 1 order by total_h desc""")
q("select hour(ts) AS h, round(sum(ms_played)/3.6e6) AS hours from plays group by 1 order by 1")
q("select count(*) AS plays_in_gap from plays where ts::date between '2020-08-10' and '2020-08-23'")
q("select conn_country, count(*) from plays group by 1 order by 2 desc")
q("select round(100*avg(skipped::int),1) AS skip_pct, round(100*avg((episode_show_name is not null)::int),1) AS podcast_pct, round(100*avg((master_metadata_track_name is null and episode_show_name is null)::int),2) AS no_meta_pct from plays")
