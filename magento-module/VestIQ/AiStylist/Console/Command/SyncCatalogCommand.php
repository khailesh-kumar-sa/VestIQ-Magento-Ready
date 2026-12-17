<?php
declare(strict_types=1);

namespace VestIQ\AiStylist\Console\Command;

use Magento\Catalog\Model\Product\Attribute\Source\Status;
use Magento\Catalog\Model\Product\Visibility;
use Magento\Catalog\Model\ResourceModel\Product\CollectionFactory;
use Magento\Framework\App\State;
use Symfony\Component\Console\Command\Command;
use Symfony\Component\Console\Input\InputInterface;
use Symfony\Component\Console\Input\InputOption;
use Symfony\Component\Console\Output\OutputInterface;
use VestIQ\AiStylist\Service\VestIqClient;

class SyncCatalogCommand extends Command
{
    public function __construct(
        private readonly CollectionFactory $collectionFactory,
        private readonly VestIqClient $client,
        private readonly State $appState,
        ?string $name = null
    ) {
        parent::__construct($name);
    }

    protected function configure(): void
    {
        $this->setName('vestiq:catalog:sync')
            ->setDescription('Sync visible Magento catalog products into the VESTIQ AI Stylist & Virtual Try-On engine')
            ->addOption('limit', 'l', InputOption::VALUE_OPTIONAL, 'Maximum products to sync', 500)
            ->addOption('store', 's', InputOption::VALUE_OPTIONAL, 'Magento store ID', 0);
    }

    protected function execute(InputInterface $input, OutputInterface $output): int
    {
        try {
            $this->appState->setAreaCode(\Magento\Framework\App\Area::AREA_ADMINHTML);
        } catch (\Throwable) {
            // Area already set
        }

        $limit = max(1, (int)$input->getOption('limit'));
        $storeId = (int)$input->getOption('store');

        $collection = $this->collectionFactory->create();
        $collection->addAttributeToSelect('*')
            ->addStoreFilter($storeId)
            ->addAttributeToFilter('status', Status::STATUS_ENABLED)
            ->addAttributeToFilter('visibility', ['neq' => Visibility::VISIBILITY_NOT_VISIBLE])
            ->setPageSize($limit);

        $batch = [];
        foreach ($collection as $product) {
            $batch[] = $this->client->buildProductPayload($product);
        }

        $output->writeln(sprintf('<info>Syncing %d Magento products to VESTIQ...</info>', count($batch)));
        $ok = $this->client->pushProducts($batch, 'cli_sync');

        if ($ok) {
            $output->writeln('<info>VESTIQ catalog sync complete.</info>');
            return Command::SUCCESS;
        }
        $output->writeln('<error>VESTIQ catalog sync failed. Verify system config Service URL and Shared Secret.</error>');
        return Command::FAILURE;
    }
}
