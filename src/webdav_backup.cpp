#include "webdav_backup.h"

#include <algorithm>
#include <atomic>
#include <cctype>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <functional>
#include <memory>
#include <mutex>
#include <set>
#include <thread>
#include <vector>

#include <curl/curl.h>
#include <zlib.h>

#include "cata_utility.h"
#include "cursesdef.h"
#include "color.h"
#include "filesystem.h"
#include "game.h"
#include "json.h"
#include "options.h"
#include "output.h"
#include "path_info.h"
#include "string_formatter.h"
#include "string_input_popup.h"
#include "tgz_archiver.h"
#include "translations.h"
#include "ui.h"
#include "worldfactory.h"

// ---------------------------------------------------------------------------
// 小工具
// ---------------------------------------------------------------------------
namespace
{

std::string trim_str( const std::string &s )
{
    const char *ws = " \t\r\n";
    const size_t b = s.find_first_not_of( ws );
    if( b == std::string::npos ) {
        return std::string();
    }
    const size_t e = s.find_last_not_of( ws );
    return s.substr( b, e - b + 1 );
}

std::string to_lower( std::string s )
{
    std::transform( s.begin(), s.end(), s.begin(), []( unsigned char c ) {
        return static_cast<char>( std::tolower( c ) );
    } );
    return s;
}

bool starts_with( const std::string &s, const std::string &p )
{
    return s.size() >= p.size() && s.compare( 0, p.size(), p ) == 0;
}

int hex_val( char c )
{
    if( c >= '0' && c <= '9' ) {
        return c - '0';
    }
    if( c >= 'a' && c <= 'f' ) {
        return c - 'a' + 10;
    }
    if( c >= 'A' && c <= 'F' ) {
        return c - 'A' + 10;
    }
    return -1;
}

/// URL 编码（保留 / 之外的路径分隔符由调用方控制，这里按整段编码）
std::string url_encode( const std::string &s )
{
    static const char *hex = "0123456789ABCDEF";
    std::string out;
    out.reserve( s.size() * 2 );
    for( unsigned char c : s ) {
        const bool unreserved = ( c >= 'A' && c <= 'Z' ) || ( c >= 'a' && c <= 'z' ) ||
                                ( c >= '0' && c <= '9' ) || c == '-' || c == '_' || c == '.' || c == '~';
        if( unreserved ) {
            out += static_cast<char>( c );
        } else {
            out += '%';
            out += hex[( c >> 4 ) & 0xF];
            out += hex[c & 0xF];
        }
    }
    return out;
}

std::string url_decode( const std::string &s )
{
    std::string out;
    out.reserve( s.size() );
    for( size_t i = 0; i < s.size(); i++ ) {
        if( s[i] == '%' && i + 2 < s.size() ) {
            const int hi = hex_val( s[i + 1] );
            const int lo = hex_val( s[i + 2] );
            if( hi >= 0 && lo >= 0 ) {
                out += static_cast<char>( ( hi << 4 ) | lo );
                i += 2;
                continue;
            }
        }
        out += s[i];
    }
    return out;
}

/// 服务器地址去掉误填的协议前缀、首尾空白与末尾斜杠
std::string normalize_host( const std::string &raw )
{
    std::string h = trim_str( raw );
    const std::string lower = to_lower( h );
    if( starts_with( lower, "https://" ) ) {
        h = h.substr( 8 );
    } else if( starts_with( lower, "http://" ) ) {
        h = h.substr( 7 );
    }
    while( !h.empty() && h.back() == '/' ) {
        h.pop_back();
    }
    return trim_str( h );
}

std::vector<std::string> split_dir( const std::string &path )
{
    std::vector<std::string> out;
    for( size_t i = 0; i < path.size(); ) {
        size_t p = path.find_first_of( "/\\", i );
        if( p == std::string::npos ) {
            p = path.size();
        }
        const std::string seg = trim_str( path.substr( i, p - i ) );
        if( !seg.empty() ) {
            out.push_back( seg );
        }
        i = p + 1;
    }
    return out;
}

/// 备份目录切成的各段，已剔除空段与 "." / ".."
std::vector<std::string> path_segments( const std::string &raw )
{
    std::vector<std::string> segs = split_dir( raw );
    segs.erase( std::remove_if( segs.begin(), segs.end(), []( const std::string &s ) {
        return s == "." || s == "..";
    } ), segs.end() );
    return segs;
}

/// 服务器根地址：scheme://host（末尾不带 "/"）；未填地址时返回空串
std::string base_url_of( const webdav::profile &p )
{
    const std::string host = normalize_host( p.host );
    if( host.empty() ) {
        return std::string();
    }
    return std::string( p.use_https ? "https://" : "http://" ) + host;
}

/// 备份目录 URL（末尾带 "/"）
std::string remote_base_url_of( const webdav::profile &p )
{
    std::string u = base_url_of( p );
    if( u.empty() ) {
        return std::string();
    }
    for( const std::string &seg : path_segments( p.path ) ) {
        u += "/";
        u += url_encode( seg );
    }
    u += "/";
    return u;
}

/// 取 URL 的 scheme://host 部分
std::string scheme_host( const std::string &url )
{
    const size_t p = url.find( "://" );
    if( p == std::string::npos ) {
        return std::string();
    }
    const size_t q = url.find( '/', p + 3 );
    return q == std::string::npos ? url : url.substr( 0, q );
}

std::string timestamp_str()
{
    const std::time_t t = std::time( nullptr );
    std::tm tm{};
#if defined( _WIN32 )
    localtime_s( &tm, &t );
#else
    localtime_r( &t, &tm );
#endif
    char buf[32];
    // 形如 2026-10-12_15-46-48：日期与时间都用分隔符分开，方便直接看出生成时刻；
    // 同时各段定宽，文件名按字典序即等于时间先后（新的在前）。
    std::strftime( buf, sizeof( buf ), "%Y-%m-%d_%H-%M-%S", &tm );
    return std::string( buf );
}

std::string human_size( long long s )
{
    static const char *unit[] = { "B", "KB", "MB", "GB" };
    double d = static_cast<double>( s );
    int i = 0;
    while( d >= 1024.0 && i < 3 ) {
        d /= 1024.0;
        i++;
    }
    char buf[64];
    std::snprintf( buf, sizeof( buf ), "%.1f %s", d, unit[i] );
    return std::string( buf );
}

/// 临时目录：用户目录下，避开 save 目录以免被当成世界
std::string tmp_dir()
{
    const std::string d = PATH_INFO::user_dir() + "webdav_tmp/";
    fs::create_directories( fs::u8path( d ) );
    return d;
}

std::string tmp_path( const std::string &name )
{
    return tmp_dir() + name;
}

// ---------------------------------------------------------------------------
// 配置存储（游戏设置项，见 webdav_backup.h 顶部说明）
// ---------------------------------------------------------------------------

/// 槽位里各字段在设置项名字里的后缀，顺序与下面 read_slot / write_slot 一致
const char *const SLOT_FIELD_NAMES[7] = {
    "NAME", "HOST", "PATH", "USE_HTTPS", "USER", "PASSWORD", "AUTH_DIGEST"
};

/// 槽位 0 就是设置页上看得见的 WEBDAV_*，槽位 1.. 加序号前缀
std::string slot_key( int slot, int field )
{
    if( slot <= 0 ) {
        return std::string( "WEBDAV_" ) + SLOT_FIELD_NAMES[field];
    }
    return string_format( "WEBDAV_%d_%s", slot, SLOT_FIELD_NAMES[field] );
}

/// 设置项可能还没注册好（例如极早期的工具代码），一律兜个底
bool has_option( const std::string &name )
{
    return get_options().has_option( name );
}

std::string get_str( const std::string &name )
{
    return has_option( name ) ? get_option<std::string>( name ) : std::string();
}

bool get_flag( const std::string &name, bool fallback )
{
    return has_option( name ) ? get_option<bool>( name ) : fallback;
}

int get_int( const std::string &name, int fallback )
{
    return has_option( name ) ? get_option<int>( name ) : fallback;
}

void set_opt( const std::string &name, const std::string &value )
{
    if( has_option( name ) ) {
        get_options().get_option( name ).setValue( value );
    }
}

/// 一共存了几套配置，至少 1 套（槽位 0 那套可以是空的）
int slot_count()
{
    const int n = get_int( webdav::opt::COUNT, 1 );
    return std::max( 1, std::min( n, webdav::MAX_PROFILES ) );
}

webdav::profile read_slot( int slot )
{
    webdav::profile p;
    p.name = get_str( slot_key( slot, 0 ) );
    p.host = get_str( slot_key( slot, 1 ) );
    p.path = get_str( slot_key( slot, 2 ) );
    p.use_https = get_flag( slot_key( slot, 3 ), true );
    p.user = get_str( slot_key( slot, 4 ) );
    p.password = get_str( slot_key( slot, 5 ) );
    p.auth_digest = get_flag( slot_key( slot, 6 ), false );
    return p;
}

void write_slot( int slot, const webdav::profile &p )
{
    set_opt( slot_key( slot, 0 ), p.name );
    set_opt( slot_key( slot, 1 ), p.host );
    set_opt( slot_key( slot, 2 ), p.path );
    set_opt( slot_key( slot, 3 ), p.use_https ? "true" : "false" );
    set_opt( slot_key( slot, 4 ), p.user );
    set_opt( slot_key( slot, 5 ), p.password );
    set_opt( slot_key( slot, 6 ), p.auth_digest ? "true" : "false" );
}

/// 把配置写回设置项并落盘
bool persist( const std::vector<webdav::profile> &ordered, std::string &err )
{
    for( int i = 0; i < static_cast<int>( ordered.size() ); i++ ) {
        write_slot( i, ordered[i] );
    }
    // 多余的槽位清空，免得下次增加配置时冒出上上次的残留
    for( int i = static_cast<int>( ordered.size() ); i < webdav::MAX_PROFILES; i++ ) {
        write_slot( i, webdav::profile() );
    }
    set_opt( webdav::opt::COUNT, std::to_string( static_cast<int>( ordered.size() ) ) );
    if( !get_options().save() ) {
        err = _( "保存设置失败，配置可能没有写进 options.json。" );
        return false;
    }
    return true;
}

// ---------------------------------------------------------------------------
// curl 封装
// ---------------------------------------------------------------------------

std::once_flag curl_once;

void ensure_curl()
{
    std::call_once( curl_once, []() {
        curl_global_init( CURL_GLOBAL_DEFAULT );
    } );
}

size_t discard_write( char *, size_t size, size_t nmemb, void * )
{
    return size * nmemb;
}

size_t string_write( char *ptr, size_t size, size_t nmemb, void *user )
{
    std::string *s = static_cast<std::string *>( user );
    s->append( ptr, size * nmemb );
    return size * nmemb;
}

/// 简单 RAII 包装，避免泄漏 handle 与 header 链表
struct easy_handle {
    CURL *h = nullptr;
    curl_slist *headers = nullptr;

    easy_handle() = default;
    easy_handle( const easy_handle & ) = delete;
    easy_handle &operator=( const easy_handle & ) = delete;

    ~easy_handle() {
        if( headers ) {
            curl_slist_free_all( headers );
        }
        if( h ) {
            curl_easy_cleanup( h );
        }
    }
};

bool init_handle( easy_handle &eh, const std::string &url, const webdav::profile &p,
                  std::string &err )
{
    eh.h = curl_easy_init();
    if( !eh.h ) {
        err = _( "无法初始化网络组件" );
        return false;
    }
    curl_easy_setopt( eh.h, CURLOPT_URL, url.c_str() );
    curl_easy_setopt( eh.h, CURLOPT_FOLLOWLOCATION, 1L );
    curl_easy_setopt( eh.h, CURLOPT_CONNECTTIMEOUT, webdav::WEBDAV_CONNECT_TIMEOUT );
    if( webdav::WEBDAV_TRANSFER_TIMEOUT > 0 ) {
        curl_easy_setopt( eh.h, CURLOPT_TIMEOUT, webdav::WEBDAV_TRANSFER_TIMEOUT );
    }
    if( !webdav::WEBDAV_VERIFY_SSL ) {
        // 自签名证书 / 局域网 IP 证书
        curl_easy_setopt( eh.h, CURLOPT_SSL_VERIFYPEER, 0L );
        curl_easy_setopt( eh.h, CURLOPT_SSL_VERIFYHOST, 0L );
    }
    const std::string user = trim_str( p.user );
    if( !user.empty() ) {
        curl_easy_setopt( eh.h, CURLOPT_USERNAME, user.c_str() );
        curl_easy_setopt( eh.h, CURLOPT_PASSWORD, p.password.c_str() );
        // 配置里只有「认证方式」一个开关：Digest 或 Basic，不做自动协商
        const long auth = p.auth_digest ? CURLAUTH_DIGEST : CURLAUTH_BASIC;
        curl_easy_setopt( eh.h, CURLOPT_HTTPAUTH, auth );
    }
    // 部分 WebDAV 服务（nginx 之类）不支持 Expect: 100-continue，会导致 1 分钟卡顿
    eh.headers = curl_slist_append( eh.headers, "Expect:" );
    curl_easy_setopt( eh.h, CURLOPT_HTTPHEADER, eh.headers );
    // 默认响应体丢弃，需要时调用方覆盖
    curl_easy_setopt( eh.h, CURLOPT_WRITEFUNCTION, discard_write );
    // Android 上不设置 CA 路径，使用系统默认；这里不做额外设置
    return true;
}

long response_code( CURL *h )
{
    long code = 0;
    curl_easy_getinfo( h, CURLINFO_RESPONSE_CODE, &code );
    return code;
}

std::string describe( CURLcode res, long code )
{
    if( res != CURLE_OK ) {
        return string_format( _( "网络错误：%s" ), curl_easy_strerror( res ) );
    }
    switch( code ) {
        case 401:
            return string_format( _( "认证失败（HTTP 401），请检查用户名与密码，以及认证方式（Basic/Digest）" ) );
        case 403:
            return string_format( _( "没有访问权限（HTTP 403）" ) );
        case 404:
            return string_format( _( "路径不存在（HTTP 404），请检查服务器地址与备份目录" ) );
        case 405:
            return string_format( _( "服务器不允许该操作（HTTP 405），可能不支持 WebDAV" ) );
        case 409:
            return string_format( _( "服务器上的目录不存在（HTTP 409）" ) );
        case 0:
            return string_format( _( "没有收到服务器响应" ) );
        default:
            return string_format( _( "服务器返回 HTTP %d" ), static_cast<int>( code ) );
    }
}

/// 逐级 MKCOL，失败也无所谓（目录通常已存在），由后续 PUT 兜底报错
void ensure_remote_dir( const webdav::profile &p )
{
    std::string cur = base_url_of( p );
    if( cur.empty() ) {
        return;
    }
    for( const std::string &seg : path_segments( p.path ) ) {
        cur += "/" + url_encode( seg );
        std::string err;
        easy_handle eh;
        if( !init_handle( eh, cur + "/", p, err ) ) {
            return;
        }
        curl_easy_setopt( eh.h, CURLOPT_CUSTOMREQUEST, "MKCOL" );
        curl_easy_perform( eh.h );
    }
}

// ---------------------------------------------------------------------------
// PROPFIND 解析
// ---------------------------------------------------------------------------

/// 极简 XML 扫描：只关心 response / href / getcontentlength / getlastmodified / resourcetype
std::vector<webdav::remote_file> parse_propfind( const std::string &xml, const std::string &base )
{
    std::vector<webdav::remote_file> out;
    const std::string host = scheme_host( base );
    webdav::remote_file cur;
    bool in_response = false;
    bool in_restype = false;
    std::string text;

    size_t pos = 0;
    while( pos < xml.size() ) {
        const size_t open = xml.find( '<', pos );
        if( open == std::string::npos ) {
            break;
        }
        const size_t close = xml.find( '>', open );
        if( close == std::string::npos ) {
            break;
        }
        text += xml.substr( pos, open - pos );
        std::string raw = xml.substr( open + 1, close - open - 1 );
        pos = close + 1;

        if( raw.empty() || raw[0] == '?' || raw[0] == '!' ) {
            continue; // <?xml?> / 注释
        }
        const bool closing = raw[0] == '/';
        if( closing ) {
            raw.erase( 0, 1 );
        }
        const size_t sp = raw.find_first_of( " \t\r\n" );
        if( sp != std::string::npos ) {
            raw = raw.substr( 0, sp );
        }
        bool selfclose = false;
        if( !raw.empty() && raw.back() == '/' ) {
            selfclose = true;
            raw.pop_back();
        }
        const size_t colon = raw.find( ':' );
        if( colon != std::string::npos ) {
            raw = raw.substr( colon + 1 ); // 去命名空间前缀
        }
        const std::string name = to_lower( trim_str( raw ) );

        if( !closing && !selfclose ) {
            text.clear();
            if( name == "response" ) {
                in_response = true;
                cur = webdav::remote_file();
            } else if( name == "resourcetype" ) {
                in_restype = true;
            } else if( in_restype && name == "collection" ) {
                cur.is_dir = true;
            }
            continue;
        }

        if( in_response ) {
            if( name == "href" ) {
                std::string href = trim_str( text );
                const std::string decoded = url_decode( href );
                // 取最后一段作为文件名
                std::string fname = decoded;
                while( !fname.empty() && fname.back() == '/' ) {
                    fname.pop_back();
                }
                const size_t slash = fname.find_last_of( "/\\" );
                if( slash != std::string::npos ) {
                    fname = fname.substr( slash + 1 );
                }
                cur.name = fname;
                // 组装可直接请求的 URL
                if( starts_with( href, "http://" ) || starts_with( href, "https://" ) ) {
                    cur.href = href;
                } else if( !href.empty() && href[0] == '/' ) {
                    cur.href = host + href;
                } else {
                    cur.href = base + url_encode( fname );
                }
            } else if( name == "getcontentlength" ) {
                const std::string v = trim_str( text );
                cur.size = v.empty() ? -1 : std::atoll( v.c_str() );
            } else if( name == "getlastmodified" ) {
                cur.mtime = trim_str( text );
            }
        }
        if( name == "resourcetype" ) {
            in_restype = false;
        }
        if( closing && name == "response" ) {
            if( in_response && !cur.is_dir && !cur.name.empty() ) {
                out.push_back( cur );
            }
            in_response = false;
        }
        text.clear();
    }

    std::sort( out.begin(), out.end(), []( const webdav::remote_file & a, const webdav::remote_file & b ) {
        return a.name > b.name; // 新的在前
    } );
    return out;
}

// ---------------------------------------------------------------------------
// tar.gz 解包
// ---------------------------------------------------------------------------

bool read_block( gzFile gz, char *buf )
{
    size_t got = 0;
    while( got < 512 ) {
        const int n = gzread( gz, buf + got, static_cast<unsigned>( 512 - got ) );
        if( n <= 0 ) {
            break;
        }
        got += static_cast<size_t>( n );
    }
    return got == 512;
}

long long octal_at( const char *p, size_t n )
{
    std::string s;
    for( size_t i = 0; i < n; i++ ) {
        if( p[i] == '\0' || p[i] == ' ' ) {
            break;
        }
        if( p[i] < '0' || p[i] > '7' ) {
            break;
        }
        s += p[i];
    }
    return s.empty() ? 0 : std::strtoll( s.c_str(), nullptr, 8 );
}

std::string cstr_at( const char *p, size_t n )
{
    size_t len = 0;
    while( len < n && p[len] != '\0' ) {
        len++;
    }
    return std::string( p, len );
}

bool block_is_zero( const char *p )
{
    for( int i = 0; i < 512; i++ ) {
        if( p[i] != '\0' ) {
            return false;
        }
    }
    return true;
}

// ---------------------------------------------------------------------------
// 忙碌等待窗口
// ---------------------------------------------------------------------------

std::atomic<long long> g_now{ 0 };
std::atomic<long long> g_total{ 0 };

void default_progress( long long now, long long total )
{
    g_now = now;
    g_total = total;
}

using work_fn = std::function<bool( std::string & err )>;

/// 在后台线程跑 work，主线程画一个等待窗口（带传输进度）
bool run_with_spinner( const std::string &title, const work_fn &work, std::string &err )
{
    ensure_curl();
    bool ok = false;
    std::string worker_err;
    std::atomic<bool> finished{ false };

    g_now = 0;
    g_total = 0;

    std::thread th( [&]() {
        std::string e;
        try {
            ok = work( e );
        } catch( const std::exception &ex ) {
            ok = false;
            e = ex.what();
        } catch( ... ) {
            ok = false;
            e = "unknown error";
        }
        worker_err = e;
        finished = true;
    } );

    const int width = std::max( 34, std::min( 64, TERMX - 4 ) );
    const int height = 7;
    const catacurses::window w = catacurses::newwin( height, width,
                                 point( std::max( 0, ( TERMX - width ) / 2 ), std::max( 0, ( TERMY - height ) / 2 ) ) );
    static const char *frames[] = { "|", "/", "-", "\\" };
    int tick = 0;
    while( !finished ) {
        werase( w );
        draw_border( w, c_white );
        trim_and_print( w, point( 1, 1 ), width - 2, c_white, title );
        const long long now = g_now.load();
        const long long total = g_total.load();
        if( total > 0 ) {
            const int cells = width - 4;
            const int done = static_cast<int>( std::min<long long>( cells,
                                              now * cells / std::max<long long>( 1, total ) ) );
            std::string bar;
            for( int i = 0; i < cells; i++ ) {
                bar += i < done ? "#" : ".";
            }
            trim_and_print( w, point( 1, 2 ), width - 2, c_cyan, bar );
            trim_and_print( w, point( 1, 3 ), width - 2, c_yellow,
                            string_format( "%s  %s / %s", frames[tick % 4], human_size( now ), human_size( total ) ) );
        } else {
            trim_and_print( w, point( 1, 3 ), width - 2, c_yellow,
                            string_format( _( "处理中 %s" ), frames[tick % 4] ) );
        }
        trim_and_print( w, point( 1, 5 ), width - 2, c_light_gray, _( "请耐心等待" ) );
        catacurses::wrefresh( w );
        catacurses::refresh();
        std::this_thread::sleep_for( std::chrono::milliseconds( 150 ) );
        tick++;
    }
    th.join();
    err = worker_err;
    return ok;
}

} // anonymous namespace

// ---------------------------------------------------------------------------
// 协议层
// ---------------------------------------------------------------------------
namespace webdav
{

bool profile::configured() const
{
    return !normalize_host( host ).empty();
}

std::string profile::title() const
{
    const std::string n = trim_str( name );
    return n.empty() ? ( normalize_host( host ).empty() ? _( "未命名配置" ) : host ) : n;
}

const std::vector<profile> &profiles()
{
    static std::vector<profile> cache;
    const int n = slot_count();
    cache.clear();
    cache.reserve( n );
    for( int i = 0; i < n; i++ ) {
        cache.push_back( read_slot( i ) );
    }
    return cache;
}

int active_index()
{
    return slot_count() > 0 ? 0 : -1;
}

const profile *active_profile()
{
    // 用环形缓冲：调用方可能同时持有几个返回的指针，别让它们互相踩
    static std::vector<profile> ring( 8 );
    static size_t pos = 0;
    if( !has_option( webdav::opt::HOST ) ) {
        return nullptr;
    }
    pos = ( pos + 1 ) % ring.size();
    ring[pos] = read_slot( 0 );
    return &ring[pos];
}

bool set_active_profile( int index, std::string &err )
{
    const int n = slot_count();
    if( index < 0 || index >= n ) {
        err = _( "配置不存在" );
        return false;
    }
    if( index == 0 ) {
        return true;
    }
    // 当前使用的永远是槽位 0：把目标配置和槽位 0 整组对调，
    // 这样设置页上看得见的那几项自动就是新配置，不需要额外的同步逻辑。
    const profile a = read_slot( 0 );
    const profile b = read_slot( index );
    std::vector<profile> ordered;
    ordered.push_back( b );
    for( int i = 1; i < n; i++ ) {
        ordered.push_back( i == index ? a : read_slot( i ) );
    }
    return persist( ordered, err );
}

bool save_profiles( const std::vector<profile> &list, int active, std::string &err )
{
    if( list.empty() ) {
        err = _( "至少要保留一套配置。" );
        return false;
    }
    if( static_cast<int>( list.size() ) > MAX_PROFILES ) {
        err = string_format( _( "最多只能保存 %d 套配置。" ), MAX_PROFILES );
        return false;
    }
    int idx = active;
    if( idx < 0 || idx >= static_cast<int>( list.size() ) ) {
        idx = 0;
    }
    // list[idx] 放到槽位 0，其余保持原顺序
    std::vector<profile> ordered;
    ordered.reserve( list.size() );
    ordered.push_back( list[idx] );
    for( int i = 0; i < static_cast<int>( list.size() ); i++ ) {
        if( i != idx ) {
            ordered.push_back( list[i] );
        }
    }
    return persist( ordered, err );
}

bool is_configured()
{
    const profile *p = active_profile();
    return p != nullptr && p->configured();
}

std::string remote_base_url( const profile &p )
{
    return remote_base_url_of( p );
}

std::string remote_base_url()
{
    const profile *p = active_profile();
    return p == nullptr ? std::string() : remote_base_url_of( *p );
}

/// 取当前生效的配置，没有可用配置时把原因写进 err
static const profile *require_profile( std::string &err )
{
    const profile *p = active_profile();
    if( p == nullptr || !p->configured() ) {
        err = _( "还没有配置 WebDAV 服务器。" );
        return nullptr;
    }
    return p;
}

bool test_connection( const profile &p, std::string &err )
{
    ensure_curl();
    if( !p.configured() ) {
        err = _( "这套配置还没有填服务器地址。" );
        return false;
    }
    ensure_remote_dir( p ); // 顺带建目录，建不成也不影响后面的探测结果
    const std::string url = remote_base_url_of( p );
    easy_handle eh;
    if( !init_handle( eh, url, p, err ) ) {
        return false;
    }
    static const char *body =
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>"
        "<D:propfind xmlns:D=\"DAV:\"><D:prop><D:resourcetype/></D:prop></D:propfind>";
    eh.headers = curl_slist_append( eh.headers, "Depth: 0" );
    eh.headers = curl_slist_append( eh.headers, "Content-Type: application/xml; charset=utf-8" );
    curl_easy_setopt( eh.h, CURLOPT_HTTPHEADER, eh.headers );
    curl_easy_setopt( eh.h, CURLOPT_CUSTOMREQUEST, "PROPFIND" );
    curl_easy_setopt( eh.h, CURLOPT_POSTFIELDS, body );
    curl_easy_setopt( eh.h, CURLOPT_POSTFIELDSIZE, static_cast<long>( std::strlen( body ) ) );

    const CURLcode res = curl_easy_perform( eh.h );
    const long code = response_code( eh.h );
    if( res != CURLE_OK ) {
        err = describe( res, code );
        return false;
    }
    if( code == 200 || code == 207 || code == 204 || code == 301 || code == 302 ) {
        return true;
    }
    err = describe( res, code );
    return false;
}

bool test_connection( std::string &err )
{
    const profile *p = require_profile( err );
    if( p == nullptr ) {
        return false;
    }
    return test_connection( *p, err );
}

bool list_files( std::vector<remote_file> &out, std::string &err )
{
    ensure_curl();
    const profile *pp = require_profile( err );
    if( pp == nullptr ) {
        return false;
    }
    const profile &p = *pp;
    const std::string url = remote_base_url_of( p );
    easy_handle eh;
    if( !init_handle( eh, url, p, err ) ) {
        return false;
    }
    static const char *body =
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>"
        "<D:propfind xmlns:D=\"DAV:\"><D:prop>"
        "<D:displayname/><D:getcontentlength/><D:getlastmodified/><D:resourcetype/>"
        "</D:prop></D:propfind>";
    eh.headers = curl_slist_append( eh.headers, "Depth: 1" );
    eh.headers = curl_slist_append( eh.headers, "Content-Type: application/xml; charset=utf-8" );
    curl_easy_setopt( eh.h, CURLOPT_HTTPHEADER, eh.headers );
    curl_easy_setopt( eh.h, CURLOPT_CUSTOMREQUEST, "PROPFIND" );
    curl_easy_setopt( eh.h, CURLOPT_POSTFIELDS, body );
    curl_easy_setopt( eh.h, CURLOPT_POSTFIELDSIZE, static_cast<long>( std::strlen( body ) ) );

    std::string resp;
    curl_easy_setopt( eh.h, CURLOPT_WRITEFUNCTION, string_write );
    curl_easy_setopt( eh.h, CURLOPT_WRITEDATA, &resp );

    const CURLcode res = curl_easy_perform( eh.h );
    const long code = response_code( eh.h );
    if( res != CURLE_OK ) {
        err = describe( res, code );
        return false;
    }
    if( code != 207 && code != 200 && code != 301 && code != 302 ) {
        err = describe( res, code );
        return false;
    }
    out = parse_propfind( resp, url );
    return true;
}

struct upload_ctx {
    std::istream *in = nullptr;
    long long total = 0;
    long long sent = 0;
    progress_cb cb;
};

size_t upload_read( char *buf, size_t size, size_t nmemb, void *user )
{
    upload_ctx *c = static_cast<upload_ctx *>( user );
    const std::streamsize want = static_cast<std::streamsize>( size * nmemb );
    c->in->read( buf, want );
    const std::streamsize got = c->in->gcount();
    c->sent += got;
    if( c->cb ) {
        c->cb( c->sent, c->total );
    }
    return static_cast<size_t>( got );
}

bool upload_file( const std::string &local_path, const std::string &remote_name,
                  std::string &err, progress_cb cb )
{
    ensure_curl();
    const profile *pp = require_profile( err );
    if( pp == nullptr ) {
        return false;
    }
    const profile &p = *pp;
    ensure_remote_dir( p );

    cata::ifstream fin( fs::u8path( local_path ), std::ios::binary );
    if( !fin.is_open() ) {
        err = string_format( _( "无法读取本地文件：%s" ), local_path );
        return false;
    }
    fin.seekg( 0, std::ios::end );
    const std::streamoff fsize = fin.tellg();
    fin.seekg( 0, std::ios::beg );
    if( fsize < 0 ) {
        err = _( "无法获取本地文件大小" );
        return false;
    }

    const std::string url = remote_base_url_of( p ) + url_encode( remote_name );
    easy_handle eh;
    if( !init_handle( eh, url, p, err ) ) {
        return false;
    }

    upload_ctx ctx;
    ctx.in = &fin;
    ctx.total = static_cast<long long>( fsize );
    ctx.cb = cb;

    curl_easy_setopt( eh.h, CURLOPT_UPLOAD, 1L );
    curl_easy_setopt( eh.h, CURLOPT_READFUNCTION, upload_read );
    curl_easy_setopt( eh.h, CURLOPT_READDATA, &ctx );
    curl_easy_setopt( eh.h, CURLOPT_INFILESIZE_LARGE, static_cast<curl_off_t>( fsize ) );

    const CURLcode res = curl_easy_perform( eh.h );
    const long code = response_code( eh.h );
    if( res != CURLE_OK ) {
        err = describe( res, code );
        return false;
    }
    if( code != 200 && code != 201 && code != 204 && code != 0 ) {
        err = describe( res, code );
        return false;
    }
    return true;
}

struct download_ctx {
    std::ostream *out = nullptr;
    long long total = 0;
    long long got = 0;
    progress_cb cb;
};

size_t download_write( char *ptr, size_t size, size_t nmemb, void *user )
{
    download_ctx *c = static_cast<download_ctx *>( user );
    const std::streamsize n = static_cast<std::streamsize>( size * nmemb );
    c->out->write( ptr, n );
    c->got += n;
    if( c->cb ) {
        c->cb( c->got, c->total );
    }
    return c->out->good() ? static_cast<size_t>( n ) : 0;
}

bool download_file( const remote_file &file, const std::string &local_path,
                    std::string &err, progress_cb cb )
{
    ensure_curl();
    const profile *pp = require_profile( err );
    if( pp == nullptr ) {
        return false;
    }
    const fs::path p = fs::u8path( local_path );
    if( p.has_parent_path() ) {
        std::error_code ec;
        fs::create_directories( p.parent_path(), ec );
    }
    cata::ofstream fout( p, std::ios::binary | std::ios::trunc );
    if( !fout.is_open() ) {
        err = string_format( _( "无法写入本地文件：%s" ), local_path );
        return false;
    }

    easy_handle eh;
    if( !init_handle( eh, file.href, *pp, err ) ) {
        return false;
    }
    download_ctx ctx;
    ctx.out = &fout;
    ctx.total = file.size > 0 ? file.size : 0;
    ctx.cb = cb;

    curl_easy_setopt( eh.h, CURLOPT_WRITEFUNCTION, download_write );
    curl_easy_setopt( eh.h, CURLOPT_WRITEDATA, &ctx );

    const CURLcode res = curl_easy_perform( eh.h );
    const long code = response_code( eh.h );
    fout.close();
    if( res != CURLE_OK ) {
        err = describe( res, code );
        return false;
    }
    if( code != 200 && code != 206 && code != 0 ) {
        err = describe( res, code );
        return false;
    }
    return true;
}

bool delete_file( const std::string &remote_name, std::string &err )
{
    ensure_curl();
    const profile *pp = require_profile( err );
    if( pp == nullptr ) {
        return false;
    }
    const std::string url = remote_base_url_of( *pp ) + url_encode( remote_name );
    easy_handle eh;
    if( !init_handle( eh, url, *pp, err ) ) {
        return false;
    }
    curl_easy_setopt( eh.h, CURLOPT_CUSTOMREQUEST, "DELETE" );
    const CURLcode res = curl_easy_perform( eh.h );
    const long code = response_code( eh.h );
    if( res != CURLE_OK ) {
        err = describe( res, code );
        return false;
    }
    if( code != 200 && code != 202 && code != 204 && code != 404 && code != 0 ) {
        err = describe( res, code );
        return false;
    }
    return true;
}

// ---------------------------------------------------------------------------
// 打包 / 解包
// ---------------------------------------------------------------------------

std::string pack_world( const std::string &world_name, std::string &err )
{
    const fs::path save_root = fs::u8path( PATH_INFO::savedir() );
    const fs::path world_dir = save_root / fs::u8path( world_name );
    std::error_code ec;
    if( !fs::is_directory( world_dir, ec ) ) {
        err = string_format( _( "找不到世界目录：%s" ), world_dir.u8string() );
        return std::string();
    }

    // 本地临时文件名只用 ASCII，避免中文路径在部分平台上打不开压缩包
    const std::string arc_path = tmp_path( "backup_" + timestamp_str() + ".tar.gz" );
    std::remove( arc_path.c_str() );

    tgz_archiver tgz( arc_path );
    for( fs::recursive_directory_iterator it( world_dir, ec ), end; it != end; it.increment( ec ) ) {
        if( ec ) {
            break;
        }
        const fs::path dep = it->path().lexically_relative( save_root ); // 保留世界目录名作为顶层
        if( !tgz.add_file( it->path(), dep ) ) {
            err = string_format( _( "打包失败：%s" ), it->path().u8string() );
            return std::string();
        }
    }
    tgz.finalize();

    if( !file_exist( fs::u8path( arc_path ) ) ) {
        err = _( "生成压缩包失败" );
        return std::string();
    }
    return arc_path;
}

bool unpack_archive( const std::string &archive_path, std::string &err,
                     std::vector<std::string> *restored, bool overwrite )
{
    gzFile gz = gzopen( archive_path.c_str(), "rb" );
    if( !gz ) {
        err = string_format( _( "无法打开压缩包：%s" ), archive_path );
        return false;
    }
    const fs::path dest = fs::u8path( PATH_INFO::savedir() );
    std::error_code ec;
    fs::create_directories( dest, ec );

    std::vector<char> raw( 512 );
    bool ok = true;
    std::set<std::string> roots;  // 压缩包里的顶层目录，即世界名

    while( read_block( gz, raw.data() ) ) {
        if( block_is_zero( raw.data() ) ) {
            break; // tar 结束标记
        }
        std::string name = cstr_at( raw.data(), 100 );
        const std::string prefix = cstr_at( raw.data() + 345, 155 );
        if( !prefix.empty() ) {
            name = prefix + "/" + name;
        }
        const long long size = octal_at( raw.data() + 124, 12 );
        const char typeflag = raw.data()[156];

        if( name.empty() ) {
            continue;
        }
        const std::vector<std::string> segs = split_dir( name );
        // 防目录穿越
        bool bad = false;
        for( const std::string &seg : segs ) {
            if( seg == ".." ) {
                bad = true;
            }
        }
        if( bad || segs.empty() ) {
            continue;
        }

        const std::string root = segs.front();
        roots.insert( root );

        if( typeflag == '5' ) {
            continue; // 目录条目，写文件时自动建父目录
        }
        if( typeflag != '0' && typeflag != '\0' && typeflag != '7' ) {
            continue; // 符号链接等一律跳过
        }

        const fs::path target = dest / fs::u8path( name );
        std::error_code fec;
        // overwrite=false 时保留本地已有文件；无论写不写都要把数据块读完，否则流会错位
        const bool write_it = overwrite || !fs::exists( target, fec );

        cata::ofstream fout;
        if( write_it ) {
            if( target.has_parent_path() ) {
                fs::create_directories( target.parent_path(), ec );
            }
            fout.open( target, std::ios::binary | std::ios::trunc );
            if( !fout.is_open() ) {
                err = string_format( _( "无法写入：%s" ), target.u8string().c_str() );
                ok = false;
                break;
            }
        }
        long long left = size;
        while( left > 0 ) {
            const size_t want = static_cast<size_t>( std::min<long long>( left, 512 ) );
            if( !read_block( gz, raw.data() ) ) {
                ok = false;
                break;
            }
            if( write_it ) {
                fout.write( raw.data(), static_cast<std::streamsize>( want ) );
            }
            left -= static_cast<long long>( want );
        }
        if( write_it ) {
            fout.close();
        }
        if( !ok ) {
            break;
        }
    }
    gzclose( gz );

    if( !ok ) {
        return false;
    }
    if( restored ) {
        restored->assign( roots.begin(), roots.end() );
    }
    return true;
}

// ---------------------------------------------------------------------------
// 高层流程
// ---------------------------------------------------------------------------

/// 按 WEBDAV_MAX_KEEP 清理最旧的备份
void trim_old_backups( std::string &err )
{
    if( WEBDAV_MAX_KEEP <= 0 ) {
        return;
    }
    std::vector<remote_file> files;
    if( !list_files( files, err ) ) {
        return;
    }
    if( static_cast<int>( files.size() ) <= WEBDAV_MAX_KEEP ) {
        return;
    }
    // parse_propfind 已按名称倒序，末尾即最旧
    for( size_t i = WEBDAV_MAX_KEEP; i < files.size(); i++ ) {
        std::string e;
        delete_file( files[i].name, e );
    }
}

bool backup_world( const std::string &world_name, std::string &err, progress_cb cb )
{
    std::string arc = pack_world( world_name, err );
    if( arc.empty() ) {
        return false;
    }
    const std::string remote_name = world_name + "_" + timestamp_str() + ".tar.gz";
    const bool ok = upload_file( arc, remote_name, err, cb );
    std::remove( arc.c_str() );
    if( !ok ) {
        return false;
    }
    std::string ignored;
    trim_old_backups( ignored );
    return true;
}

bool restore_world( const remote_file &file, std::string &err,
                    std::vector<std::string> *restored, progress_cb cb )
{
    const std::string arc = tmp_path( "restore_" + timestamp_str() + ".tar.gz" );
    std::remove( arc.c_str() );
    if( !download_file( file, arc, err, cb ) ) {
        std::remove( arc.c_str() );
        return false;
    }
    if( !unpack_archive( arc, err, restored, true ) ) {
        std::remove( arc.c_str() );
        return false;
    }
    std::remove( arc.c_str() );
    return true;
}

// ---------------------------------------------------------------------------
// 菜单
// ---------------------------------------------------------------------------

static std::string current_world_name()
{
    if( world_generator && world_generator->active_world ) {
        return world_generator->active_world->world_name;
    }
    return std::string();
}

/// 没配置服务器时给个明确指引
static bool require_config()
{
    if( webdav::is_configured() ) {
        return true;
    }
    popup( _( "还没有可用的 WebDAV 配置。\n请在「设置 → WebDAV云存档 → 配置列表」里新增一个配置，填好服务器地址、备份目录和账号密码。" ) );
    return false;
}

/// 密码在界面上只显示星号
static std::string masked_password( const std::string &s )
{
    if( s.empty() ) {
        return _( "（未设置）" );
    }
    return std::string( std::min<size_t>( s.size(), 16 ), '*' );
}

/// 弹一个单行输入框；用户取消时保持原值
static void ask_string( const std::string &title, const std::string &desc, std::string &target )
{
    string_input_popup sp;
    sp.title( title ).description( desc ).text( target ).max_length( 200 );
    const std::string entered = sp.query_string();
    if( !sp.canceled() ) {
        target = trim_str( entered );
    }
}

/// 编辑一套配置；index = -1 表示新建。返回 true 表示配置列表被改动过
static bool edit_profile_screen( int index )
{
    const std::vector<profile> list = webdav::profiles();
    const bool is_new = index < 0 || index >= static_cast<int>( list.size() );
    profile p;
    if( !is_new ) {
        p = list[index];
    }
    // 槽位 0 永远是当前使用的那套
    const bool is_current = !is_new && index == 0;

    // 前缀 PF_ 是为了避开 <fcntl.h> 里的 F_TEST / F_GETLK 等宏
    enum field : int {
        PF_NAME = 0,
        PF_HOST,
        PF_PATH,
        PF_HTTPS,
        PF_USER,
        PF_PASS,
        PF_DIGEST,
        PF_USE,
        PF_TEST,
        PF_SAVE,
        PF_DELETE,
        PF_CANCEL
    };

    while( true ) {
        uilist m;
        if( is_new ) {
            m.text = _( "新增 WebDAV 配置\n回车修改所选项。填好后选“保存”，保存后会自动切换到这一套。" );
        } else if( is_current ) {
            m.text = string_format(
                         _( "编辑配置：%s（当前使用中）\n回车修改所选项，改完记得“保存”。" ), p.title() );
        } else {
            m.text = string_format( _( "编辑配置：%s\n回车修改所选项，改完记得“保存”。" ), p.title() );
        }
        m.addentry_col( PF_NAME, true, 'n', _( "名称" ), p.title() );
        m.addentry_col( PF_HOST, true, 'h', _( "服务器地址" ),
                        p.host.empty() ? _( "（必填）例：dav.jianguoyun.com" ) : p.host );
        m.addentry_col( PF_PATH, true, 'p', _( "备份目录" ),
                        p.path.empty() ? _( "（根目录）" ) : p.path );
        m.addentry_col( PF_HTTPS, true, 's', _( "使用 HTTPS" ), p.use_https ? _( "是" ) : _( "否" ) );
        m.addentry_col( PF_USER, true, 'u', _( "用户名" ),
                        p.user.empty() ? _( "（不认证）" ) : p.user );
        m.addentry_col( PF_PASS, true, 'w', _( "密码" ), masked_password( p.password ) );
        m.addentry_col( PF_DIGEST, true, 'a', _( "认证方式" ),
                        p.auth_digest ? _( "Digest" ) : _( "Basic" ) );
        m.addentry_col( PF_USE, !is_new && !is_current, 'c', _( "设为当前使用" ),
                        is_current ? _( "已经在用了" )
                        : ( is_new ? _( "保存后自动切换" ) : _( "切换到这个服务器" ) ) );
        m.addentry_col( PF_TEST, true, 't', _( "测试连接" ), _( "用还没保存的内容试一下" ) );
        m.addentry_col( PF_SAVE, true, 'v', _( "保存" ), "" );
        m.addentry_col( PF_DELETE, !is_new, 'x',
                        list.size() <= 1 ? _( "清空此配置" ) : _( "删除此配置" ),
                        is_new ? _( "新建的配置还没保存" ) : "" );
        m.addentry_col( PF_CANCEL, true, 0, _( "返回" ), "" );
        m.query();

        switch( m.ret ) {
            case PF_NAME:
                ask_string( _( "名称" ), _( "只是给自己看的标签，例如「坚果云」「家里 NAS」。" ), p.name );
                break;
            case PF_HOST:
                ask_string( _( "服务器地址" ), _( "不要带 http:// 或 https://，端口用冒号跟在后面。\n"
                                                  "例：dav.jianguoyun.com   或   192.168.1.10:5244" ), p.host );
                break;
            case PF_PATH:
                ask_string( _( "备份目录" ), _( "服务器上存放备份的目录，用 / 分级，程序会自动逐级创建。\n"
                                                "留空表示放在根目录。例：dav/CDDA_Breeze" ), p.path );
                break;
            case PF_HTTPS:
                p.use_https = !p.use_https;
                break;
            case PF_USER:
                ask_string( _( "用户名" ), _( "留空表示不发送认证信息。" ), p.user );
                break;
            case PF_PASS:
                ask_string( _( "密码" ), _( "坚果云等服务需要填“应用密码”而不是登录密码。\n"
                                            "密码以明文保存在 config/options.json 里。" ), p.password );
                break;
            case PF_DIGEST:
                p.auth_digest = !p.auth_digest;
                break;
            case PF_USE: {
                if( is_new || is_current ) {
                    break;
                }
                // 顺手把当前编辑的内容一起存下来，免得切过去以后改动丢了
                std::vector<profile> out = webdav::profiles();
                out[index] = p;
                std::string err;
                if( !webdav::save_profiles( out, index, err ) ) {
                    popup( _( "切换失败\n%s" ), err );
                    break;
                }
                popup( _( "已切换到：%s" ), p.title() );
                return true;
            }
            case PF_TEST: {
                if( !p.configured() ) {
                    popup( _( "请先填写服务器地址。" ) );
                    break;
                }
                const profile probe = p;
                std::string err;
                const bool ok = run_with_spinner( _( "正在连接服务器" ), [&probe]( std::string & e ) {
                    return webdav::test_connection( probe, e );
                }, err );
                if( ok ) {
                    popup( _( "连接成功，服务器可用。" ) );
                } else {
                    popup( _( "连接失败\n%s" ), err );
                }
                break;
            }
            case PF_SAVE: {
                if( !p.configured() ) {
                    popup( _( "服务器地址不能为空。" ) );
                    break;
                }
                if( trim_str( p.name ).empty() ) {
                    p.name = normalize_host( p.host );
                }
                std::vector<profile> out = webdav::profiles();
                int active = 0;
                if( is_new ) {
                    if( static_cast<int>( out.size() ) >= MAX_PROFILES ) {
                        popup( _( "最多只能保存 %d 套配置，请先删掉一个。" ), MAX_PROFILES );
                        break;
                    }
                    out.push_back( p );
                    // 刚建好的一般就是要用的，保存后直接切过去
                    active = static_cast<int>( out.size() ) - 1;
                } else {
                    out[index] = p;
                }
                std::string err;
                if( !webdav::save_profiles( out, active, err ) ) {
                    popup( _( "保存失败\n%s" ), err );
                    break;
                }
                if( is_new ) {
                    popup( _( "已保存并切换到：%s" ), p.title() );
                }
                return true;
            }
            case PF_DELETE: {
                if( is_new ) {
                    break;
                }
                std::vector<profile> out = webdav::profiles();
                if( out.size() <= 1 ) {
                    if( !query_yn( _( "这是最后一套配置，删除会把它清空（服务器地址、账号、密码都清掉）。\n"
                                      "云端已有的备份不会被删除。\n\n确定清空？" ) ) ) {
                        break;
                    }
                    out[0] = profile();
                    std::string err;
                    if( !webdav::save_profiles( out, 0, err ) ) {
                        popup( _( "清空失败\n%s" ), err );
                        break;
                    }
                    popup( _( "已清空配置。" ) );
                    return true;
                }
                if( !query_yn( _( "确定删除配置 \"%s\"？\n云端已有的备份不会被删除。" ), p.title() ) ) {
                    break;
                }
                out.erase( out.begin() + index );
                std::string err;
                if( !webdav::save_profiles( out, 0, err ) ) {
                    popup( _( "删除失败\n%s" ), err );
                    break;
                }
                return true;
            }
            case PF_CANCEL:
            case UILIST_CANCEL:
            default:
                return false;
        }
    }
}

static std::string pick_world_name()
{
    const std::vector<std::string> names = world_generator->all_worldnames();
    if( names.empty() ) {
        return std::string();
    }
    uilist m;
    m.text = _( "选择要备份的世界" );
    for( size_t i = 0; i < names.size(); i++ ) {
        m.addentry( static_cast<int>( i ), true, 0, names[i] );
    }
    m.query();
    if( m.ret < 0 || static_cast<size_t>( m.ret ) >= names.size() ) {
        return std::string();
    }
    return names[m.ret];
}

static bool do_switch_profile();

/// 配置列表：列出全部配置，回车编辑；N 新增、C 切换当前使用
/// 返回 true 表示至少改过一次（改动都已经写盘）
static bool do_profiles()
{
    // 固定 id 跟"第 i 项"分开，避免和列表下标撞车
    constexpr int NEW_ID = 1000;
    constexpr int SWITCH_ID = 1001;
    bool changed = false;

    while( true ) {
        const std::vector<profile> list = webdav::profiles();
        const int cur = webdav::active_index();
        const bool can_add = static_cast<int>( list.size() ) < MAX_PROFILES;

        uilist m;
        std::string head = string_format(
                               _( "WebDAV 配置列表\n共 %d 套，带 * 的是当前使用的那一套。\n\n"
                                  "回车：编辑所选配置    N：新增    C：切换当前使用    ESC：返回" ),
                               static_cast<int>( list.size() ) );
        if( list.size() == 1 && !list[0].configured() ) {
            head += _( "\n\n现在还没有配置过服务器，选第一项填地址和账号即可。" );
        }
        m.text = head;
        for( size_t i = 0; i < list.size(); i++ ) {
            const bool on = static_cast<int>( i ) == cur;
            const std::string label = ( on ? "* " : "  " ) + list[i].title();
            const std::string col = list[i].configured() ? remote_base_url_of( list[i] )
                                    : _( "（未填服务器地址）" );
            m.addentry_col( static_cast<int>( i ), true,
                            i < 9 ? static_cast<int>( '1' ) + static_cast<int>( i ) : 0, label, col );
        }
        m.addentry_col( NEW_ID, can_add, 'n', _( "新增配置" ),
                        can_add ? string_format( _( "最多 %d 套" ), MAX_PROFILES )
                        : _( "已经到上限了，先删掉一个" ) );
        m.addentry_col( SWITCH_ID, list.size() > 1, 'c', _( "切换当前使用" ),
                        list.size() > 1 ? "" : _( "只有一套配置" ) );
        m.query();

        if( m.ret < 0 ) {
            return changed;
        }
        if( m.ret == NEW_ID ) {
            changed = edit_profile_screen( -1 ) || changed;
            continue;
        }
        if( m.ret == SWITCH_ID ) {
            changed = do_switch_profile() || changed;
            continue;
        }
        if( m.ret < static_cast<int>( list.size() ) ) {
            changed = edit_profile_screen( m.ret ) || changed;
        }
    }
}

/// 切换当前使用的配置；返回 true 表示真的切过去了
static bool do_switch_profile()
{
    const std::vector<profile> list = webdav::profiles();
    if( list.size() <= 1 ) {
        popup( _( "只有一套配置，没有可以切换的对象。\n请先在“配置列表”里新增一套。" ) );
        return false;
    }
    const int cur = webdav::active_index();

    uilist m;
    m.text = _( "切换 WebDAV 配置\n备份、恢复、删除云端备份都作用在所选的配置上。" );
    for( size_t i = 0; i < list.size(); i++ ) {
        const bool on = static_cast<int>( i ) == cur;
        m.addentry_col( static_cast<int>( i ), true,
                        i < 9 ? static_cast<int>( '1' ) + static_cast<int>( i ) : 0,
                        ( on ? _( "使用中：" ) : "" ) + list[i].title(),
                        list[i].configured() ? remote_base_url_of( list[i] ) : _( "（未填服务器地址）" ) );
    }
    m.query();
    if( m.ret < 0 || m.ret >= static_cast<int>( list.size() ) || m.ret == cur ) {
        return false;
    }
    std::string err;
    if( !webdav::set_active_profile( m.ret, err ) ) {
        popup( _( "切换失败\n%s" ), err );
        return false;
    }
    popup( _( "已切换到配置：%s" ), list[m.ret].title() );
    return true;
}

static void do_test()
{
    if( !require_config() ) {
        return;
    }
    std::string err;
    const bool ok = run_with_spinner( _( "正在连接服务器" ), []( std::string & e ) {
        return webdav::test_connection( e );
    }, err );
    if( ok ) {
        popup( _( "连接成功，服务器可用。" ) );
    } else {
        popup( _( "连接失败\n%s" ), err );
    }
}

static void do_backup( const bool in_game )
{
    if( !require_config() ) {
        return;
    }
    std::string world = current_world_name();
    if( world.empty() ) {
        world = pick_world_name();
    }
    if( world.empty() ) {
        popup( _( "没有找到可备份的世界。" ) );
        return;
    }
    if( !query_yn( _( "把世界 \"%s\" 备份到云端？\n%s" ), world, webdav::remote_base_url() ) ) {
        return;
    }
    // 存档必须在主线程完成
    if( in_game && world == current_world_name() ) {
        g->save();
    }
    const std::string world_name = world;
    std::string err;
    const bool ok = run_with_spinner( _( "正在打包并上传存档" ), [&world_name]( std::string & e ) {
        return webdav::backup_world( world_name, e, default_progress );
    }, err );
    if( ok ) {
        popup( _( "备份完成。" ) );
    } else {
        popup( _( "备份失败\n%s" ), err );
    }
}

static void do_restore( const bool in_game )
{
    if( !require_config() ) {
        return;
    }
    std::vector<remote_file> files;
    std::string err;
    if( !run_with_spinner( _( "正在获取云端备份列表" ), [&files]( std::string & e ) {
        return webdav::list_files( files, e );
    }, err ) ) {
        popup( _( "获取列表失败\n%s" ), err );
        return;
    }
    if( files.empty() ) {
        popup( _( "云端还没有任何备份。" ) );
        return;
    }

    uilist m;
    m.text = string_format( _( "选择要恢复的备份\n来源：%s" ), remote_base_url() );
    for( size_t i = 0; i < files.size(); i++ ) {
        const remote_file &f = files[i];
        std::string label = f.name;
        if( f.size > 0 ) {
            label += "  (" + human_size( f.size ) + ")";
        }
        if( !f.mtime.empty() ) {
            label += "  " + f.mtime;
        }
        m.addentry( static_cast<int>( i ), true, 0, label );
    }
    m.query();
    if( m.ret < 0 || static_cast<size_t>( m.ret ) >= files.size() ) {
        return;
    }
    const remote_file chosen = files[m.ret];

    if( !query_yn( _( "恢复 \"%s\"？\n本地同名的存档文件将被覆盖。" ), chosen.name ) ) {
        return;
    }

    std::vector<std::string> restored;
    std::string rerr;
    const bool ok = run_with_spinner( _( "正在下载并恢复存档" ), [&]( std::string & e ) {
        return webdav::restore_world( chosen, e, &restored, default_progress );
    }, rerr );

    if( !ok ) {
        popup( _( "恢复失败\n%s" ), rerr );
        return;
    }

    if( !in_game ) {
        // 主菜单下可以安全地重新扫描世界列表
        world_generator->init();
    }
    std::string what;
    for( const std::string &w : restored ) {
        if( !what.empty() ) {
            what += ", ";
        }
        what += w;
    }
    if( what.empty() ) {
        what = chosen.name;
    }
    if( in_game ) {
        popup( _( "恢复完成：%s\n请退出到主菜单后重新进入游戏。" ), what );
    } else {
        popup( _( "恢复完成：%s" ), what );
    }
}

bool quick_backup( std::string &err )
{
    if( !require_config() ) {
        err = _( "还没有可用的 WebDAV 配置。" );
        return false;
    }
    const std::string world_name = current_world_name();
    if( world_name.empty() ) {
        err = _( "当前不在任何世界中。" );
        return false;
    }
    // 存档必须在主线程完成
    g->save();
    return run_with_spinner( _( "正在快速备份到云端" ), [&world_name]( std::string &e ) {
        return webdav::backup_world( world_name, e, default_progress );
    }, err );
}

bool quick_load( std::string &err )
{
    if( !require_config() ) {
        err = _( "还没有可用的 WebDAV 配置。" );
        return false;
    }
    const std::string world_name = current_world_name();
    if( world_name.empty() ) {
        err = _( "当前不在任何世界中。" );
        return false;
    }

    // 列出云端备份，按名称倒序（新的在前）；前缀匹配当前世界名，取最新一份。
    std::vector<remote_file> files;
    if( !run_with_spinner( _( "正在获取云端备份列表" ), [&files]( std::string &e ) {
        return webdav::list_files( files, e );
    }, err ) ) {
        return false;
    }

    const std::string prefix = world_name + "_";
    const remote_file *chosen = nullptr;
    for( const remote_file &f : files ) {
        if( f.name.compare( 0, prefix.size(), prefix ) == 0 ) {
            chosen = &f;
            break;
        }
    }
    if( chosen == nullptr ) {
        popup( _( "云端还没有世界 \"%s\" 的备份，无法快速读档。\n请先用「快速存档到 WebDAV」上传一次。" ),
               world_name );
        err.clear();
        return false;
    }
    const remote_file picked = *chosen;

    if( !query_yn( _( "从云端最新备份 \"%s\" 快速读档？\n"
                      "当前进度以及对本地存档的改动都会丢失，本地同名存档将被覆盖。" ),
                   picked.name ) ) {
        err.clear();
        return false;
    }

    std::vector<std::string> restored;
    if( !run_with_spinner( _( "正在下载并恢复存档" ), [&]( std::string &e ) {
        return webdav::restore_world( picked, e, &restored, default_progress );
    }, err ) ) {
        return false;
    }
    popup( _( "已恢复云端备份：%s" ), picked.name );
    return true;
}

/// 管理界面的按键回调：空格勾选 / A 全选
struct manage_cb : public uilist_callback {
    std::vector<char> *marks = nullptr;
    std::vector<std::string> *labels = nullptr;

    /// 把勾选状态写回每一行的显示文本
    void sync( uilist *menu ) {
        for( size_t i = 0; i < menu->entries.size() && i < labels->size(); i++ ) {
            menu->entries[i].txt = string_format( "[%s] %s",
                                   ( *marks )[i] ? "X" : " ",
                                   ( *labels )[i] );
        }
    }

    bool key( const input_context &, const input_event &event, int entnum,
              uilist *menu ) override {
        const int ch = event.get_first_input();
        // 空格：勾选 / 取消当前项
        if( ch == ' ' ) {
            if( entnum >= 0 && entnum < static_cast<int>( marks->size() ) ) {
                ( *marks )[entnum] = ( *marks )[entnum] ? 0 : 1;
                sync( menu );
            }
            return true;
        }
        // A：全选 / 全不选
        if( ch == 'a' || ch == 'A' ) {
            bool has_unmarked = false;
            for( char m : *marks ) {
                if( !m ) {
                    has_unmarked = true;
                    break;
                }
            }
            std::fill( marks->begin(), marks->end(), has_unmarked ? 1 : 0 );
            sync( menu );
            return true;
        }
        return false;
    }

    void refresh( uilist *menu ) override {
        sync( menu );
    }
};

/// 管理云端备份：支持空格多选、批量删除，删完留在菜单里可以接着删
static void do_manage()
{
    if( !require_config() ) {
        return;
    }

    while( true ) {
        std::vector<remote_file> files;
        std::string err;
        if( !run_with_spinner( _( "正在获取云端备份列表" ), [&files]( std::string & e ) {
            return webdav::list_files( files, e );
        }, err ) ) {
            popup( _( "获取列表失败\n%s" ), err );
            return;
        }
        if( files.empty() ) {
            popup( _( "云端已经没有备份了。" ) );
            return;
        }

        std::vector<std::string> labels;
        labels.reserve( files.size() );
        for( const remote_file &f : files ) {
            std::string label = f.name;
            if( f.size > 0 ) {
                label += "  (" + human_size( f.size ) + ")";
            }
            if( !f.mtime.empty() ) {
                label += "  " + f.mtime;
            }
            labels.push_back( label );
        }
        std::vector<char> marks( files.size(), 0 );

        manage_cb cb;
        cb.marks = &marks;
        cb.labels = &labels;

        uilist m;
        m.text = string_format( _( "管理云端备份（%s）\n空格：勾选 / 取消当前项    A：全选 / 全不选\n"
                                   "回车：删除所有勾选项（没勾选就删当前项）    ESC：返回上级菜单" ),
                                remote_base_url() );
        // key 传 0 = 不分配字母热键，避免和上面的 A / 空格冲突
        for( size_t i = 0; i < files.size(); i++ ) {
            m.addentry( static_cast<int>( i ), true, 0, labels[i] );
        }
        m.callback = &cb;
        m.query();
        if( m.ret < 0 || static_cast<size_t>( m.ret ) >= files.size() ) {
            return;    // ESC 取消
        }

        // 收集待删目标：有勾选就删勾选项，否则退化为删当前这一项
        std::vector<std::string> targets;
        for( size_t i = 0; i < marks.size(); i++ ) {
            if( marks[i] ) {
                targets.push_back( files[i].name );
            }
        }
        if( targets.empty() ) {
            targets.push_back( files[m.ret].name );
        }

        const size_t total = targets.size();
        if( !query_yn( _( "确定删除 %d 个云端备份？此操作不可恢复。" ), static_cast<int>( total ) ) ) {
            continue;    // 回到列表，不退出
        }

        std::vector<std::string> failed;
        const bool ok = run_with_spinner( _( "正在删除云端备份" ),
        [&targets, &failed]( std::string & e ) {
            for( const std::string &name : targets ) {
                std::string one_err;
                if( !webdav::delete_file( name, one_err ) ) {
                    failed.push_back( name + "：" + one_err );
                }
            }
            if( !failed.empty() ) {
                e = string_format( _( "%d 个删除失败" ), static_cast<int>( failed.size() ) );
                return false;
            }
            return true;
        }, err );

        if( ok ) {
            popup( _( "已删除 %d 个备份。" ), static_cast<int>( total ) );
        } else {
            std::string detail;
            for( const std::string &f : failed ) {
                detail += "\n" + f;
            }
            popup( string_format( _( "删除完成 %d 个，失败 %d 个：%s" ),
                                  static_cast<int>( total - failed.size() ),
                                  static_cast<int>( failed.size() ), detail ) );
        }
        // 继续下一轮：重新拉取列表，直到云端清空或按 ESC
    }
}

void show_menu( const bool in_game )
{
    ensure_curl();

    enum choice : int {
        C_TEST = 0,
        C_BACKUP,
        C_RESTORE,
        C_MANAGE,
        C_SWITCH,
        C_PROFILES
    };

    // 切换配置 / 配置列表做完还回到这个菜单，其它操作做完就退出，
    // 免得备份完手滑又点一次、或恢复完在游戏里乱翻。
    while( true ) {
        const std::vector<profile> list = profiles();
        const int cur = active_index();
        const bool ready = is_configured();

        uilist menu;
        if( ready ) {
            menu.text = string_format(
                            _( "WebDAV 云存档\n当前配置：%s（共 %d 套）\n%s" ),
                            list[cur].title(), static_cast<int>( list.size() ), remote_base_url() );
        } else {
            menu.text = _( "WebDAV 云存档\n当前配置还没有填服务器地址，请到“配置列表”里补上。" );
        }
        menu.addentry( C_TEST, ready, '1', _( "测试服务器连接" ) );
        menu.addentry( C_BACKUP, ready, '2', _( "备份存档到云端" ) );
        menu.addentry( C_RESTORE, ready, '3', _( "从云端恢复存档" ) );
        menu.addentry( C_MANAGE, ready, '4', _( "管理云端备份（删除）" ) );
        menu.addentry( C_SWITCH, list.size() > 1, '5', _( "切换配置" ) );
        menu.addentry( C_PROFILES, true, '6', _( "配置列表（新增 / 编辑 / 切换 / 删除）" ) );
        menu.query();

        switch( menu.ret ) {
            case C_TEST:
                do_test();
                return;
            case C_BACKUP:
                do_backup( in_game );
                return;
            case C_RESTORE:
                do_restore( in_game );
                return;
            case C_MANAGE:
                do_manage();
                return;
            case C_SWITCH:
                do_switch_profile();
                break;
            case C_PROFILES:
                do_profiles();
                break;
            default:
                return;
        }
    }
}

bool show_profile_list()
{
    ensure_curl();
    return do_profiles();
}

} // namespace webdav
