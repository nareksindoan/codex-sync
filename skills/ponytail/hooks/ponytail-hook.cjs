const path=require('path'),fs=require('fs');
const state=path.join(__dirname,'..','state');
fs.mkdirSync(state,{recursive:true});
process.env.PLUGIN_DATA=process.env.CLAUDE_CONFIG_DIR=state;
const name=process.argv[2];
if(!['activate','subagent','mode-tracker'].includes(name))throw Error('unknown hook');
require('./ponytail-'+name+'.js');
