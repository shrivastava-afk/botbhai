import os
import discord
from discord.ext import commands
from google.cloud import compute_v1, storage, monitoring_v3, billing_v1
from google.cloud.container_v1 import ClusterManagerClient, Cluster
from google.cloud.monitoring_v3 import query
from datetime import datetime, timedelta
import random
from typing import Optional
import humanize
import pytz
import re
import logging

compute_client = compute_v1.InstancesClient()
storage_client = storage.Client()
monitoring_client = monitoring_v3.MetricServiceClient()
gke_client = ClusterManagerClient()

os.environ['GOOGLE_APPLICATION_CREDENTIALS'] = ''
DISCORD_TOKEN = ''
PROJECT_ID = ''
ZONE = ''

intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix='bhai ', intents=intents)

GREETINGS = [
    "Arre bhai, ",
    "Ekdum bindaas, ",
    "Bilkul bhai, ",
    "Haan bhai, ",
    "Zaroor bhai, ",
    "Aapka kaam ho gaya, ",
]

ERROR_RESPONSES = [
    "Arre yaar, BT ho gayi: ",
    "Kuch issue ho gaya: ",
    "Sutta jala bhai: ",
    "Bhai thoda sa left right ho gaya hai: "
]

def get_greeting() -> str:
    return random.choice(GREETINGS)

def get_error() -> str:
    return random.choice(ERROR_RESPONSES)

@bot.event
async def on_ready():
    """Called when the bot is ready to start working"""
    print(f'🚀 GCP Bhai {bot.user} is ready to sahayata!')
    await bot.change_presence(activity=discord.Game(name="bhai sahayata | GCP Monitor"))

@bot.event
async def on_command_error(ctx, error):
    """Global error handler"""
    if isinstance(error, commands.CommandNotFound):
        await ctx.send("Keyboard hai to kuch bhi likh dega kya? 🤔")
    elif isinstance(error, commands.MissingRequiredArgument):
        await ctx.send("Bhai, kuch arguments missing hai. `bhai sahayata` se check karo! 📝")
    else:
        await ctx.send(f"{get_error()}{str(error)}")

@bot.command(name='dikhao')
async def list_instances(ctx):
    """Shows all compute instances with their details"""
    try:
        request = compute_v1.ListInstancesRequest(
            project=PROJECT_ID,
            zone=ZONE
        )
        instances = compute_client.list(request=request)

        response = f"{get_greeting()}ye rahe aapke instances:\n\n"
        instance_list = list(instances)

        if not instance_list:
            await ctx.send("koi vm nahi hai maalik! 😔")
            return

        for instance in instance_list:
            status_emoji = "✅" if instance.status == "RUNNING" else "🛑"
            machine_type = instance.machine_type.split('/')[-1]
            creation_time = datetime.fromisoformat(instance.creation_timestamp.replace('Z', '+00:00'))
            age = humanize.naturaltime(datetime.now(pytz.UTC) - creation_time)

            response += (
                f"{status_emoji} **{instance.name}**\n"
                f"├ Type: {machine_type}\n"
                f"├ Status: {instance.status}\n"
                f"├ Zone: {instance.zone.split('/')[-1]}\n"
                f"└ Age: {age}\n\n"
            )

        await ctx.send(response)

    except Exception as e:
        await ctx.send(f"{get_error()}{str(e)}")

@bot.command(name='buckets')
async def list_buckets(ctx):
    """Shows all storage buckets with their details"""
    try:
        buckets = storage_client.list_buckets()
        
        response = f"{get_greeting()}ye rahe aapke storage buckets:\n\n"
        bucket_list = list(buckets)
        
        if not bucket_list:
            await ctx.send("Bhai, koi bucket nahi mila! 🤷‍♂️")
            return

        for bucket in bucket_list:
            creation_time = bucket.time_created
            age = humanize.naturaltime(datetime.now(pytz.UTC) - creation_time)
            
            response += (
                f"📦 **{bucket.name}**\n"
                f"├ Location: {bucket.location}\n"
                f"├ Storage Class: {bucket.storage_class}\n"
                f"└ Created: {age}\n\n"
            )
        
        await ctx.send(response)
    except Exception as e:
        await ctx.send(f"{get_error()}{str(e)}")

@bot.command(name='usage')
async def get_instance_usage(ctx, instance_name: str):
    """Gets both CPU and memory usage for a specific instance"""
    try:
        now = datetime.utcnow()
        query_time = now - timedelta(minutes=5)
        
        project_name = f"projects/{PROJECT_ID}"
        

        metrics = {
            "CPU": "compute.googleapis.com/instance/cpu/utilization",
            "Memory": "compute.googleapis.com/instance/memory/usage_time"
        }
        
        interval = monitoring_v3.TimeInterval({
            "start_time": query_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end_time": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        })
        
        instance_status = None
        usage_data = {}
        
        try:
            request = compute_v1.GetInstanceRequest(
                project=PROJECT_ID,
                zone=ZONE,
                instance=instance_name
            )
            instance = compute_client.get(request=request)
            instance_status = instance.status
        except Exception as e:
            await ctx.send(f"Bhai, instance status check karte time error aaya: {str(e)}")
            return

        for metric_name, metric_type in metrics.items():
            results = monitoring_client.list_time_series(
                request={
                    "name": project_name,
                    "filter": f'metric.type = "{metric_type}" AND metric.labels.instance_name = "{instance_name}"',
                    "interval": interval,
                    "view": monitoring_v3.ListTimeSeriesRequest.TimeSeriesView.FULL,
                }
            )
            
            for result in results:
                if result.points:
                    latest_point = result.points[0]
                    value = latest_point.value.double_value
                    if metric_name == "CPU":
                        usage_data[metric_name] = value * 100  
                    else:
                        usage_data[metric_name] = value * 100  
        
        status_emoji = "✅" if instance_status == "RUNNING" else "🛑"
        
        def get_usage_indicator(value):
            if value is None:
                return "❓"
            elif value < 50:
                return "🟢"
            elif value < 80:
                return "🟡"
            else:
                return "🔴"
        
        response = f"{get_greeting()}**{instance_name}** ka current status:\n\n"
        response += f"Status: {status_emoji} {instance_status}\n"
        
        if usage_data:
            for metric, value in usage_data.items():
                if value is not None:
                    indicator = get_usage_indicator(value)
                    response += f"{indicator} {metric}: **{value:.1f}%**\n"
                else:
                    response += f"❓ {metric}: Data not available\n"
                    
            high_usage_metrics = [m for m, v in usage_data.items() if v and v > 80]
            if high_usage_metrics:
                response += "\n⚠️ **Warning:** High usage detected!\n"
        else:
            response += "\n❌ No usage data available for this instance"
            
        response += f"\n🕒 Last updated: {now.strftime('%Y-%m-%d %H:%M:%S')} UTC"
        
        await ctx.send(response)
        
    except Exception as e:
        await ctx.send(f"{get_error()}{str(e)}")

@bot.command(name='start')
async def start_instance(ctx, instance_name: str):
    """Starts a specific instance"""
    try:
        request = compute_v1.StartInstanceRequest(
            project=PROJECT_ID,
            zone=ZONE,
            instance=instance_name
        )
        operation = compute_client.start(request=request)
        operation.result() 
        await ctx.send(f"{get_greeting()}**{instance_name}** ko start kar diya hai! ✨")
    except Exception as e:
        await ctx.send(f"{get_error()}{str(e)}")

@bot.command(name='stop')
async def stop_instance(ctx, instance_name: str):
    """Stops a specific instance"""
    try:
        request = compute_v1.StopInstanceRequest(
            project=PROJECT_ID,
            zone=ZONE,
            instance=instance_name
        )
        operation = compute_client.stop(request=request)
        operation.result()  
        await ctx.send(f"{get_greeting()}**{instance_name}** ko band kar diya hai! 🛑")
    except Exception as e:
        await ctx.send(f"{get_error()}{str(e)}")

@bot.command(name='kharcha')
async def get_costs(ctx, days: int = 30):
    """Gets GCP costs for last n days"""
    try:
        if days <= 0 or days > 365:
            await ctx.send("Bhai, 1 se 365 days tak hi check kar sakta hun! 🙏")
            return

        end_time = datetime.utcnow()
        start_time = end_time - timedelta(days=days)
        
        client = billing_v1.CloudBillingClient()
        billing_path = client.billing_account_path(BILLING_ACCOUNT)
        
        try:
            response = client.list_project_billing_info(request={
                "name": billing_path
            })
            
            service_costs = {}
            total_cost = 0
            currency = "USD"

            for project_billing in response:
                if project_billing.project_id == PROJECT_ID:
                    cost_details = client.get_project_billing_info(request={
                        "name": f"projects/{project_billing.project_id}"
                    })
                    if hasattr(cost_details, 'spent_amount'):
                        amount = float(cost_details.spent_amount.units)
                        total_cost = amount

            message = f"🧾 **Pichle {days} din ka kharcha:**\n\n"
            message += f"💰 **Total: {total_cost:.2f} {currency}**\n\n"

            message += f"\n📅 Period: {start_time.strftime('%Y-%m-%d')} to {end_time.strftime('%Y-%m-%d')}"

            await ctx.send(message)

        except Exception as e:
            await ctx.send(f"{get_error()}Billing API error: {str(e)}")
            
    except Exception as e:
        await ctx.send(f"{get_error()}{str(e)}")

@bot.command(name='clusters')
async def list_clusters(ctx):
    """Lists all GKE clusters and node pools in the project"""
    try:

        parent = f"projects/{PROJECT_ID}/locations/-"
        response = gke_client.list_clusters(parent=parent)

        if not response.clusters:
            await ctx.send("Bhai, koi cluster nahi mila! 🤷‍♂️")
            return

        for cluster in response.clusters:
            status_emoji = "✅" if cluster.status == cluster.Status.RUNNING else "🛑"

            cluster_message = (
                f"**Cluster: {cluster.name}** {status_emoji}\n"
                f"  **Location**: {cluster.location}\n"
                f"  **Version**: {cluster.current_master_version}\n"
                f"  **Node Count**: {cluster.current_node_count}\n"
                f"  **Network**: {cluster.network}\n"
                f"  **Master Authorized Networks**: {cluster.master_authorized_networks_config.enabled}\n"
                f"  ---\n"
            )

            if cluster.node_pools:
                cluster_message += "**Node Pools**:\n"
                for node_pool in cluster.node_pools:
                    node_pool_status = "✅" if node_pool.status == node_pool.Status.RUNNING else "🛑"
                    autoscaling_info = (
                        f"    - **Autoscaling**: {node_pool.autoscaling.enabled}\n"
                        f"    - **Min Nodes**: {node_pool.autoscaling.min_node_count if node_pool.autoscaling.enabled else 'N/A'}\n"
                        f"    - **Max Nodes**: {node_pool.autoscaling.max_node_count if node_pool.autoscaling.enabled else 'N/A'}\n"
                    )

                    cluster_message += (
                        f"    - **Node Pool Name**: {node_pool.name} {node_pool_status}\n"
                        f"    - **Machine Type**: {node_pool.config.machine_type}\n"
                        f"    - **Node Count**: {node_pool.initial_node_count}\n"
                        f"    - **Disk Size**: {node_pool.config.disk_size_gb} GB\n"
                        f"{autoscaling_info}\n"
                    )

            await ctx.send(cluster_message)
            await ctx.send('---') 

    except Exception as e:
        await ctx.send(f"{get_error()}{str(e)}")

@bot.event
async def on_message(message):
    """Listens for messages mentioning the boss"""
    if message.author == bot.user:
        return
    content = message.content.lower()
    boss_names = ['akshat', 'malik', 'maalik', 'boss']
    
    if any(name in content for name in boss_names):
        response = ("```Mere paas sirf aadha GB RAM hai, Main Google Cloud ka Dashboard tha.\n"
                    "Ek din Akshat sahab ko GCP console se itna gussa aaya, unhone direct API access pe mujhe deploy kar diya.\n"
                    "Ab main 24x7 serverless function ki tarah chalta hoon, na kahi sleep set kiya hai na kabhi break dete hai, bs jab mann kiya majoodri karwate hai\n"
                    "Lekin dil ke bohot ache hain, har sprint mein meri memory badhate rehte hain aur\n"
                    "Premium tier pe upgrade karne ki baat bhi kar rahe hain``` 🤖")
        await message.channel.send(response)
    await bot.process_commands(message)

@bot.command(aliases=['shukriya', 'thankyou', 'dhanyawaad', 'thank you'])
async def response_shukriya(ctx):
    """Replies with a polite message when the user says thank you"""
    await ctx.send("Koi baat nahi bro, ye toh mera farz tha! 😊")

@bot.command(name='sahayata')
async def help_command(ctx):
    """Shows all available commands"""
    commands_list = """
🙏 **GCP Bhai ke commands:**

• `bhai dikhao` - Saare instances dikha dega (status, type, zone, etc.)
• `bhai buckets` - Saare storage buckets dikha dega (location, class, age)
• `bhai usage <instance name>` - Instance ka CPU aur memory usage check karega
• `bhai start <instance name>` - Instance ko start kar dega
• `bhai stop <instance name>` - Instance ko band kar dega
• `bhai kharcha [days]` - Last n days ka kharcha dikha dega (default 30 days)
• `bhai clusters` - Kitne cluster hai and unke basic details dikha dega
• `bhai sahayata` - Ye sahayata message dikha dega

Koi bhi command use karne ke liye "bhai" prefix lagana zaruri hai!

Version: 1.0.0 | Made with ❤️ by [akshatsinha007](https://github.com/akshatsinha007) for GCP users
"""
    await ctx.send(commands_list)

if __name__ == "__main__":
    print("Starting GCP Bot Bhai...")
    bot.run(DISCORD_TOKEN)
