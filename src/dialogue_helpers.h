#pragma once
#ifndef CATA_SRC_DIALOGUE_HELPERS_H
#define CATA_SRC_DIALOGUE_HELPERS_H

#include "global_vars.h"
#include "math_exp.h"
#include <optional>
#include "rng.h"
#include "type_id.h"
#include <type_traits>

struct dialogue;
class npc;

using talkfunction_ptr = std::add_pointer<void ( npc & )>::type;
using dialogue_fun_ptr = std::add_pointer<void( npc & )>::type;

using trial_mod = std::pair<std::string, int>;

template<class T>
struct talk_effect_fun_t {
    private:
        std::function<void( const T &d )> function;
        std::vector<std::pair<int, itype_id>> likely_rewards;

    public:
        talk_effect_fun_t() = default;
        explicit talk_effect_fun_t( const talkfunction_ptr & );
        explicit talk_effect_fun_t( const std::function<void( npc & )> & );
        explicit talk_effect_fun_t( const std::function<void( const T &d )> & );
        void set_companion_mission( const std::string &role_id );
        void set_add_effect( const JsonObject &jo, const std::string &member, bool is_npc = false );
        void set_remove_effect( const JsonObject &jo, const std::string &member, bool is_npc = false );
        void set_add_trait( const JsonObject &jo, const std::string &member, bool is_npc = false );
        void set_remove_trait( const JsonObject &jo, const std::string &member, bool is_npc = false );
        void set_mutate( const JsonObject &jo, const std::string &member, bool is_npc = false );
        void set_mutate_category( const JsonObject &jo, const std::string &member, bool is_npc = false );
        void set_add_bionic( const JsonObject &jo, const std::string &member, bool is_npc = false );
        void set_lose_bionic( const JsonObject &jo, const std::string &member, bool is_npc = false );
        void set_message( const JsonObject &jo, const std::string &member, bool is_npc = false );
        void set_add_wet( const JsonObject &jo, const std::string &member, bool is_npc );
        void set_assign_activity( const JsonObject &jo, const std::string &member, bool is_npc = false );
        void set_assign_mission( const JsonObject &jo, const std::string &member );
        void set_finish_mission( const JsonObject &jo, const std::string &member );
        void set_remove_active_mission( const JsonObject &jo, const std::string &member );
        void set_offer_mission( const JsonObject &jo, const std::string &member );
        void set_make_sound( const JsonObject &jo, const std::string &member, bool is_npc );
        void set_run_eocs( const JsonObject &jo, const std::string &member );
        // MOD_CAMP_API_V1，当前营地持久数据与就近营地调度。
        void set_camp_value( const JsonObject &jo, const std::string &member );
        void set_clear_camp_value( const JsonObject &jo, const std::string &member );
        void set_run_eocs_for_nearby_camp( const JsonObject &jo, const std::string &member );
        void set_run_npc_eocs( const JsonObject &jo, const std::string &member, bool is_npc );
        void set_queue_eocs( const JsonObject &jo, const std::string &member );
        void set_switch( const JsonObject &jo, const std::string &member );
        void set_roll_remainder( const JsonObject &jo, const std::string &member, bool is_npc );
        void set_weighted_list_eocs( const JsonObject &jo, const std::string &member );
        void set_mod_healthy( const JsonObject &jo, const std::string &member, bool is_npc );
        void set_cast_spell( const JsonObject &jo, const std::string &member, bool is_npc,
                             bool targeted = false );
        void set_lightning();
        void set_next_weather();
        void set_hp( const JsonObject &jo, const std::string &member, bool is_npc );
        void set_sound_effect( const JsonObject &jo, const std::string &member );
        void set_add_var( const JsonObject &jo, const std::string &member, bool is_npc = false );
        void set_remove_var( const JsonObject &jo, const std::string &member, bool is_npc = false );
        void set_adjust_var( const JsonObject &jo, const std::string &member, bool is_npc = false );
        void set_u_spawn_item( const JsonObject &jo, const std::string &member );
        void set_u_buy_item( const JsonObject &jo, const std::string &member );
        void set_u_spend_cash( const JsonObject &jo, const std::string &member );
        void set_u_sell_item( const JsonObject &jo, const std::string &member );
        void set_consume_item( const JsonObject &jo, const std::string &member, bool is_npc = false );
        void set_remove_item_with( const JsonObject &jo, const std::string &member, bool is_npc = false );
        void set_npc_change_faction( const JsonObject &jo, const std::string &member );
        void set_npc_change_class( const JsonObject &jo, const std::string &member );
        void set_npc_personality( const JsonObject &jo, const std::string &member, bool modify );
        void set_npc_movement_policy( const JsonObject &jo, const std::string &member );
        void set_change_faction_rep( const JsonObject &jo, const std::string &member );
        void set_add_debt( const std::vector<trial_mod> &debt_modifiers );
        void set_toggle_npc_rule( const JsonObject &jo, const std::string &member );
        void set_set_npc_rule( const JsonObject &jo, const std::string &member );
        void set_clear_npc_rule( const JsonObject &jo, const std::string &member );
        void set_npc_engagement_rule( const JsonObject &jo, const std::string &member );
        void set_npc_aim_rule( const JsonObject &jo, const std::string &member );
        void set_npc_cbm_reserve_rule( const JsonObject &jo, const std::string &member );
        void set_npc_cbm_recharge_rule( const JsonObject &jo, const std::string &member );
        void set_location_variable( const JsonObject &jo, const std::string &member, bool is_npc );
        // 0.H 兼容层：{"location_variable_adjust": {<var>}, "x_adjust": <int|[min,max]>, ...}
        void set_location_variable_adjust( const JsonObject &jo, const std::string &member );
        void set_transform_radius( const JsonObject &jo, const std::string &member, bool is_npc );
        void set_transform_line( const JsonObject &jo, const std::string &member );
        void set_place_override( const JsonObject &jo, const std::string &member );
        void set_mapgen_update( const JsonObject &jo, const std::string &member );
        void set_alter_timed_events( const JsonObject &jo, const std::string &member );
        void set_revert_location( const JsonObject &jo, const std::string &member );
        void set_npc_goal( const JsonObject &jo, const std::string &member );
        void set_bulk_trade_accept( const JsonObject &jo, const std::string &member, bool is_npc = false );
        void set_npc_gets_item( bool to_use );
        void set_add_mission( const JsonObject &jo, const std::string &member );
        const std::vector<std::pair<int, itype_id>> &get_likely_rewards() const;
        void set_u_buy_monster( const JsonObject &jo, const std::string &member );
        void set_u_learn_recipe( const JsonObject &jo, const std::string &member );
        void set_npc_first_topic( const JsonObject &jo, const std::string &member );
        void set_add_morale( const JsonObject &jo, const std::string &member, bool is_npc );
        void set_lose_morale( const JsonObject &jo, const std::string &member, bool is_npc );
        void set_add_faction_trust( const JsonObject &jo, const std::string &member );
        void set_lose_faction_trust( const JsonObject &jo, const std::string &member );
        void set_arithmetic( const JsonObject &jo, const std::string &member, bool no_result );
        // 0.H 兼容层：{"if":...,"then":...,"else":...} 条件效果
        void set_math( const JsonObject &jo, const std::string &member );
        void set_if_then_else( const JsonObject &jo );
        // ---- 0.H 兼容层新增效果 ----
        /** {"map_spawn_item": <itype>, "loc"|"target_var": <var>, "count": <n>, "container": <itype>} */
        void set_map_spawn_item( const JsonObject &jo, const std::string &member );
        /** {"run_eoc_selector": [<eoc id>...], "names": [...], "allow_cancel": bool} */
        void set_run_eoc_selector( const JsonObject &jo, const std::string &member );
        /** {"u_query_tile": "around"|"line_of_sight"|"anywhere", "target_var": <var>, "range": n, "message": str} */
        void set_u_query_tile( const JsonObject &jo, const std::string &member, bool is_npc = false );
        /** {"u_run_inv_eocs": "all"|"worn", "search_data": [...], "true_eocs": [...], "false_eocs": [...]} */
        void set_run_inv_eocs( const JsonObject &jo, const std::string &member );
        /** {"set_condition": <name>, "condition": {...}} */
        void set_set_condition( const JsonObject &jo, const std::string &member );
        void set_set_string_var( const JsonObject &jo, const std::string &member );
        void set_custom_light_level( const JsonObject &jo, const std::string &member );
        void set_spawn_monster( const JsonObject &jo, const std::string &member, bool is_npc );
        void set_spawn_npc( const JsonObject &jo, const std::string &member, bool is_npc );
        void set_field( const JsonObject &jo, const std::string &member, bool is_npc );
        void set_teleport( const JsonObject &jo, const std::string &member, bool is_npc );
        void set_give_equipment( const JsonObject &jo, const std::string &member );
        void set_open_dialogue( const JsonObject &jo, const std::string &member );
        void set_take_control( const JsonObject &jo );
        void set_take_control_menu();
        void operator()( const T &d ) const {
            if( !function ) {
                return;
            }
            return function( d );
        }
};

/**
 * 0.H 兼容层：u_val 的「保留名」取值（如 mid_autumn_holiday_year）。
 * 这些名字不对应真实存在的人物变量，而是引擎提供的只读计算值。
 * 实现在 condition.cpp。@return 命中并写入 out 时为 true。
 */
bool read_reserved_u_val( const std::string &name, std::string &out );

struct var_info {
    var_info( var_type in_type, std::string in_name ): type( in_type ),
        name( std::move( in_name ) ) {}
    var_info( var_type in_type, std::string in_name, std::string in_default_val ): type( in_type ),
        name( std::move( in_name ) ), default_val( std::move( in_default_val ) ) {}
    var_type type;
    std::string name;
    std::string default_val;
    /** 0.H 兼容层：{"var_val": ...} —— name 是「持有真正变量名的那个变量」，需运行期再解一次引用。 */
    bool indirect = false;
};

template<class T>
static std::string read_var_value( const var_info &info, const T &d )
{
    // 0.H 兼容层：var_val 间接引用。先取出真正的变量名，再按外层作用域读取。
    if( info.indirect ) {
        var_info holder( var_type::context, info.name );
        const std::string actual = read_var_value( holder, d );
        if( actual.empty() ) {
            return info.default_val;
        }
        var_info resolved( info.type, actual, info.default_val );
        return read_var_value( resolved, d );
    }
    std::string ret_val;
    // 0.H 兼容层：u_val 保留名（引擎计算值，如 mid_autumn_holiday_year）优先，
    // 否则会走到 talker::get_value 去查一个根本不存在的变量。
    if( info.type == var_type::u && read_reserved_u_val( info.name, ret_val ) ) {
        return ret_val;
    }
    global_variables &globvars = get_globals();
    switch( info.type ) {
        case var_type::global:
            ret_val = globvars.get_global_value( info.name );
            break;
        case var_type::u:
            ret_val = d.actor( false )->get_value( info.name );
            break;
        case var_type::npc:
            ret_val = d.actor( true )->get_value( info.name );
            break;
        case var_type::faction:
            debugmsg( "Not implemented yet." );
            break;
        case var_type::party:
            debugmsg( "Not implemented yet." );
            break;
        case var_type::context:
            // 0.H 兼容层：context_val（实现在 condition.cpp，需要 dialogue 完整定义）
            if constexpr( std::is_same<T, dialogue>::value ) {
                ret_val = read_context_var( d, info.name );
            }
            break;
        default:
            debugmsg( "Invalid type." );
            break;
    }
    if( ret_val.empty() ) {
        ret_val = info.default_val;
    }
    return ret_val;
}

template<class T>
struct str_or_var {
    std::optional<std::string> str_val;
    std::optional<var_info> var_val;
    std::optional<std::string> default_val;
    std::string evaluate( const T &d ) const {
        if( str_val.has_value() ) {
            return str_val.value();
        } else if( var_val.has_value() ) {
            std::string val = read_var_value( var_val.value(), d );
            if( !val.empty() ) {
                return std::string( val );
            }
            if( default_val.has_value() ) {
                return default_val.value();
            } else {
                std::string var_name = var_val.value().name;
                if( var_name.find( "npctalk_var" ) != std::string::npos ) {
                    var_name = var_name.substr( 12 );
                }
                debugmsg( "No default value provided for str_or_var_part while encountering unused variable %s.  Add a \"default_str\" member to prevent this.",
                          var_name );
                return "";
            }
        } else {
            debugmsg( "No valid value for str_or_var_part." );
            return "";
        }
    }
};

template<class T>
struct int_or_var_part {
    std::optional<int> int_val;
    std::optional<var_info> var_val;
    std::optional<int> default_val;
    std::optional<talk_effect_fun_t<T>> arithmetic_val;
    std::function<int( const T &d )> dynamic_val;
    /// 0.H 兼容层：{"math": [ ... ]} 作为数值来源
    std::optional<math_exp> math_val;
    int evaluate( const T &d ) const {
        if( dynamic_val ) {
            return dynamic_val( d );
        } else if( int_val.has_value() ) {
            return int_val.value();
        } else if( var_val.has_value() ) {
            std::string val = read_var_value( var_val.value(), d );
            if( !val.empty() ) {
                return std::stoi( val );
            }
            if( default_val.has_value() ) {
                return default_val.value();
            } else {
                std::string var_name = var_val.value().name;
                if( var_name.find( "npctalk_var" ) != std::string::npos ) {
                    var_name = var_name.substr( 12 );
                }
                debugmsg( "No default value provided for int_or_var_part while encountering unused variable %s.  Add a \"default\" member to prevent this.",
                          var_name );
                return 0;
            }
        } else if( arithmetic_val.has_value() ) {
            arithmetic_val.value()( d );
            var_info info = var_info( var_type::global, "temp_var" );
            std::string val = read_var_value( info, d );
            if( !val.empty() ) {
                return std::stoi( val );
            } else {
                debugmsg( "No valid arithmetic value for int_or_var_part." );
                return 0;
            }
        } else if( math_val.has_value() ) {
            if constexpr( std::is_same<T, dialogue>::value ) {
                return static_cast<int>( math_val.value().evaluate( d ) );
            } else {
                debugmsg( "math 取值只支持 dialogue 上下文。" );
                return 0;
            }
        } else {
            return 0;
        }
    }
};

template<class T>
struct int_or_var {
    bool pair = false;
    int_or_var_part<T> min;
    int_or_var_part<T> max;
    int evaluate( const T &d ) const {
        if( pair ) {
            return rng( min.evaluate( d ), max.evaluate( d ) );
        } else {
            return min.evaluate( d );
        }
    }
};

template<class T>
struct duration_or_var_part {
    std::optional<time_duration> dur_val;
    std::optional<var_info> var_val;
    std::optional<time_duration> default_val;
    std::optional<talk_effect_fun_t<T>> arithmetic_val;
    /// 0.H 兼容层：{"math": [ ... ]} 作为时长来源（单位：回合）
    std::optional<math_exp> math_val;
    time_duration evaluate( const T &d ) const {
        if( dur_val.has_value() ) {
            return dur_val.value();
        } else if( var_val.has_value() ) {
            std::string val = read_var_value( var_val.value(), d );
            if( !val.empty() ) {
                time_duration ret_val;
                ret_val = time_duration::from_turns( std::stoi( val ) );
                return ret_val;
            }
            if( default_val.has_value() ) {
                return default_val.value();
            } else {
                std::string var_name = var_val.value().name;
                if( var_name.find( "npctalk_var" ) != std::string::npos ) {
                    var_name = var_name.substr( 12 );
                }
                debugmsg( "No default value provided for duration_or_var_part while encountering unused variable %s.  Add a \"default\" member to prevent this.",
                          var_name );
                return 0_seconds;
            }
        } else if( arithmetic_val.has_value() ) {
            arithmetic_val.value()( d );
            var_info info = var_info( var_type::global, "temp_var" );
            std::string val = read_var_value( info, d );
            if( !val.empty() ) {
                time_duration ret_val;
                ret_val = time_duration::from_turns( std::stoi( val ) );
                return ret_val;
            } else {
                debugmsg( "No valid arithmetic value for duration_or_var_part." );
                return 0_seconds;
            }
        } else if( math_val.has_value() ) {
            if constexpr( std::is_same<T, dialogue>::value ) {
                return time_duration::from_turns( static_cast<int>( math_val.value().evaluate( d ) ) );
            } else {
                debugmsg( "math 取值只支持 dialogue 上下文。" );
                return 0_seconds;
            }
        } else {
            debugmsg( "No valid value for duration_or_var_part." );
            return 0_seconds;
        }
    }
};

template<class T>
struct duration_or_var {
    bool pair = false;
    duration_or_var_part<dialogue> min;
    duration_or_var_part<dialogue> max;
    time_duration evaluate( const T &d ) const {
        if( pair ) {
            return rng( min.evaluate( d ), max.evaluate( d ) );
        } else {
            return min.evaluate( d );
        }
    }
};

#endif // CATA_SRC_DIALOGUE_HELPERS_H
