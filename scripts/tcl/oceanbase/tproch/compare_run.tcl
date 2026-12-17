# Called by compare_tpch.py in a fresh HammerDB CLI process for each run.
proc comparison_main {} {
    global env _ED configmysql
    dbset db mysql
    dbset bm TPC-H
    # Use exact endpoint login, including @tenant#cluster when required.
    # Queries use MySQL protocol; no schema build or OB administrative setup.
    foreach {key value} [list mysql_host $env(HDB_HOST) mysql_port $env(HDB_PORT) mysql_socket null] {
        diset connection $key $value
    }
    foreach {key value} [list mysql_tpch_user $env(HDB_USER) mysql_tpch_pass $env(HDB_PASSWORD) \
        mysql_tpch_dbase $env(HDB_DATABASE) mysql_scale_fact $env(HDB_SCALE) \
        mysql_total_querysets 1 mysql_refresh_on false mysql_tpch_obcompat false \
        mysql_cloud_query false mysql_raise_query_error true mysql_verbose false] {
        diset tpch $key $value
    }
    loadscript
    # Serialize credentials safely into the generated VU script. Never print it.
    foreach {variable value} [list user $env(HDB_USER) password $env(HDB_PASSWORD) \
        host $env(HDB_HOST) db $env(HDB_DATABASE)] {
        set pattern "(?m)^set $variable .*;#.*$"
        if {[regexp -indices $pattern $_ED(package) match] != 1} {
            error "Cannot locate generated $variable assignment"
        }
        lassign $match first last
        set _ED(package) [string replace $_ED(package) $first $last [list set $variable $value]]
    }
    # The legacy generator prints credentials in its connection command.
    set _ED(package) [string map [list {puts "login_command $login_command"} {} \
        {set login_command "mysqlconnect [ dict get $connectstring ]"} \
        {set login_command [list mysqlconnect -host $host -port $port -user $user -password $password {*}$ssl_options]}] $_ED(package)]
    set anchor {set qos [ lindex $o_s_list [ expr $q - 1 ] ]}
    if {[llength [split [string map [list $anchor \u0001] $_ED(package)] \u0001]] != 2} {
        error "Cannot uniquely locate query execution loop; refusing unmodified workload"
    }
    set replacement "$anchor\n"
    append replacement {            if {$qos == 15} {puts "Skipping Query 15 for read-only replica testing"; continue}}
    set _ED(package) [string map [list $anchor $replacement] $_ED(package)]
    # Reset RNG immediately before query generation, inside the VU interpreter.
    set anchor {set start [ clock seconds ]}
    if {[string first $anchor $_ED(package)] < 0} {error "Cannot locate query seed insertion point"}
    set _ED(package) [string map [list $anchor "expr {srand($env(HDB_SEED))}\n$anchor"] $_ED(package)]
    vuset vu 1
    vuset iterations 1
    vuset showoutput 1
    vuset logtotemp 0
    vucreate
    puts [vurun]
    while {![vucomplete]} {after 250; update}
    vudestroy
    puts "HDB_COMPARISON_COMPLETE"
}
if {[catch {comparison_main} problem]} {
    puts stderr "HDB_COMPARISON_FAILED: $problem"
    exit 1
}
exit 0
