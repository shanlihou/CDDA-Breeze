#pragma once
#ifndef CATA_SRC_WEBDAV_BACKUP_H
#define CATA_SRC_WEBDAV_BACKUP_H

#include <functional>
#include <string>
#include <vector>

/**
 * 存档的 WebDAV 备份 / 恢复。
 *
 * 协议支持：
 *   - http 与 https（由配置里的「使用 HTTPS」决定）
 *   - Basic 与 Digest 认证（由配置里的「认证方式」决定）
 *   - 目录自动创建（MKCOL）、列表（PROPFIND）、上传（PUT）、下载（GET）、删除（DELETE）
 *
 * 服务器配置支持多套并存（每一套称为一个「配置」），全部保存在游戏设置项里
 * （config/options.json），不需要用户手工编辑任何文件。
 *
 * 存储方式：
 *   - 槽位 0（= 当前使用的配置）用的就是设置页上看得见的那几项：
 *     WEBDAV_NAME / HOST / PATH / USE_HTTPS / USER / PASSWORD / AUTH_DIGEST
 *   - 槽位 1..7 用 WEBDAV_1_* ... WEBDAV_7_*，在设置界面里隐藏，只能通过
 *     「配置列表」界面读写
 *   - WEBDAV_COUNT 记录一共有几套配置
 *
 * 「切换当前使用的配置」= 把目标槽位与槽位 0 整组交换，所以设置页上看得见的
 * 永远是当前生效的那一套，用户直接在设置页改也就是在改当前配置。
 */
namespace webdav
{

// ============================================================================
//                            设 置 项 键 名
// ============================================================================

namespace opt
{
/// 打开「配置列表」界面的入口（设置页上的一行，回车即弹出列表）
constexpr const char *LIST = "WEBDAV_PROFILES";
/// 槽位 0 / 当前配置的名称
constexpr const char *NAME = "WEBDAV_NAME";
/// 槽位 0 / 当前配置的服务器地址，不含协议，例如 dav.jianguoyun.com
constexpr const char *HOST = "WEBDAV_HOST";
/// 槽位 0 / 当前配置在服务器上的备份目录，例如 dav/CDDA_Breeze
constexpr const char *PATH = "WEBDAV_PATH";
/// 槽位 0 / 是否用 https（false = http）
constexpr const char *USE_HTTPS = "WEBDAV_USE_HTTPS";
/// 槽位 0 / 用户名，留空表示不发送认证信息
constexpr const char *USER = "WEBDAV_USER";
/// 槽位 0 / 密码
constexpr const char *PASSWORD = "WEBDAV_PASSWORD";
/// 槽位 0 / 是否用 Digest 认证（false = Basic）
constexpr const char *AUTH_DIGEST = "WEBDAV_AUTH_DIGEST";
/// 一共有几套配置（1 .. MAX_PROFILES）
constexpr const char *COUNT = "WEBDAV_COUNT";
} // namespace opt

/// 最多能保存几套配置（含当前使用的那套）
constexpr int MAX_PROFILES = 8;

// ---------------------------------------------------------------------------
//                        内 部 参 数（一般不用改）
// ---------------------------------------------------------------------------

/// 连接超时（秒）
constexpr long WEBDAV_CONNECT_TIMEOUT = 15;
/// 传输超时（秒），0 表示不限制（大存档上传可能需要很久）
constexpr long WEBDAV_TRANSFER_TIMEOUT = 0;
/// https 是否校验服务器证书。自签名证书、局域网 IP 证书保持 false
constexpr bool WEBDAV_VERIFY_SSL = false;
/// 云端最多保留的备份数量，超出后自动删除最旧的。0 = 不限
constexpr int WEBDAV_MAX_KEEP = 0;

// ============================================================================
//                                配 置
// ============================================================================

/// 一套 WebDAV 服务器配置
struct profile {
    /// 显示名称，例如「坚果云」「家里 NAS」；为空时用服务器地址代替
    std::string name;
    /// 服务器地址，不含协议，例如 dav.jianguoyun.com 或 192.168.1.10:5244
    std::string host;
    /// 服务器上的备份目录，用 / 分级，留空表示根目录
    std::string path;
    /// true 用 https，false 用 http
    bool use_https = true;
    /// 用户名，留空表示不发送认证信息
    std::string user;
    /// 密码
    std::string password;
    /// true 用 Digest 认证，false 用 Basic
    bool auth_digest = false;

    /// 是否已填服务器地址
    bool configured() const;
    /// 列表里显示的名字：name 为空时退化为 host
    std::string title() const;
};

/// 全部配置（至少 1 项；槽位 0 永远是当前使用的那个）
/// 注意：返回的是内部缓存，下次调用会被覆盖，需要保留请自行拷贝
const std::vector<profile> &profiles();

/// 当前使用的配置序号。只要还有槽位就恒为 0，没有任何配置时为 -1
int active_index();

/// 当前生效的配置（槽位），设置项还没初始化好时返回 nullptr
const profile *active_profile();

/// 切换当前使用的配置：把 index 与槽位 0 整组交换并写盘
bool set_active_profile( int index, std::string &err );

/// 整体保存配置列表。list[active] 会被放到槽位 0（= 当前使用），其余按原顺序
/// 依次排到后面的槽位，多余槽位清空。成功后立即写盘
bool save_profiles( const std::vector<profile> &list, int active, std::string &err );

// ============================================================================
//                                 接 口
// ============================================================================

/// 当前配置是否填好了服务器地址
bool is_configured();

/// 当前配置的备份目录 URL（末尾一定带 "/"）；未配置时返回空串
std::string remote_base_url();

/// 某一套配置的备份目录 URL（末尾一定带 "/"）；未填地址时返回空串
std::string remote_base_url( const profile &p );

/// 云端上的一个文件
struct remote_file {
    std::string name;      ///< 文件名（已 URL 解码）
    std::string href;      ///< 可直接请求的完整 URL
    long long size = 0;    ///< 字节数，未知为 -1
    std::string mtime;     ///< 服务器返回的修改时间
    bool is_dir = false;
};

/// 传输进度回调：now / total 均为字节数，total 可能为 0（未知）
using progress_cb = std::function<void( long long now, long long total )>;

/// 测试当前配置的连接与认证是否正常，失败时 err 写入原因
bool test_connection( std::string &err );

/// 测试指定配置（不影响当前使用的配置）
bool test_connection( const profile &p, std::string &err );

/// 列出当前配置备份目录中的文件（跳过目录），按名称倒序（新的在前）
bool list_files( std::vector<remote_file> &out, std::string &err );

/// 上传本地文件到备份目录，remote_name 只写文件名
bool upload_file( const std::string &local_path, const std::string &remote_name,
                  std::string &err, progress_cb cb = nullptr );

/// 下载远端文件到 local_path
bool download_file( const remote_file &file, const std::string &local_path,
                    std::string &err, progress_cb cb = nullptr );

/// 删除云端文件，remote_name 只写文件名
bool delete_file( const std::string &remote_name, std::string &err );

/// 把整个世界目录打包成 tar.gz，返回压缩包绝对路径；失败返回空串
std::string pack_world( const std::string &world_name, std::string &err );

/// 把 tar.gz 解包到存档目录。restored 可选，接收被恢复的世界名。
/// overwrite=true 覆盖同名文件，false 则保留本地已有的文件（不会删除任何东西）
bool unpack_archive( const std::string &archive_path, std::string &err,
                     std::vector<std::string> *restored = nullptr, bool overwrite = true );

/// 完整备份流程：打包 → 上传 → （可选）清理旧备份
/// @param world_name savedir 下的世界目录名
/// @param cb 进度回调
bool backup_world( const std::string &world_name, std::string &err, progress_cb cb = nullptr );

/// 完整恢复流程：下载 → 解包，restored 接收恢复出来的世界名
bool restore_world( const remote_file &file, std::string &err,
                    std::vector<std::string> *restored = nullptr, progress_cb cb = nullptr );

/// 快速备份：把当前世界先存档再上传到云端（无选单、无确认），供快捷键 / 动作菜单调用。
/// 结果提示（popup）在函数内部给出，err 保留具体失败原因。
bool quick_backup( std::string &err );

/// 快速读档：从云端找到当前世界最新的一份备份并恢复解包（保留覆盖确认）。
/// 只负责下载 + 解包，不触发游戏重载；调用方在返回 true 后需重新载入当前角色。
/// 结果提示（popup）在函数内部给出，err 保留具体失败原因。
bool quick_load( std::string &err );

/// 打开"WebDAV 云存档"菜单。
/// @param in_game 是否在游戏中（游戏中会先存档，且恢复后不刷新世界列表）
void show_menu( bool in_game = false );

/// 打开「配置列表」界面（新增 / 编辑 / 切换 / 删除）。
/// 设置界面的「配置列表」一行回车后会调用它。
/// @return true 表示改过配置（改动已经写进设置项）
bool show_profile_list();

} // namespace webdav

#endif // CATA_SRC_WEBDAV_BACKUP_H
